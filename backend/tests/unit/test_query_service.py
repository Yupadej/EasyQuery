"""The full pipeline on a SQLite library database with a scripted LLM."""

from pathlib import Path

import pytest
from sqlalchemy.engine import URL

from app.core.config import Settings
from app.db.registry import ConnectionRegistry
from app.services.query import QueryService, RetrievalService
from tests.conftest import ScriptedLLM

QUESTION = "How many times was The Dispossessed borrowed?"
GOOD_SQL = (
    "SELECT COUNT(*) AS loans FROM loans l JOIN books b ON b.id = l.book_id "
    "WHERE b.title = 'The Dispossessed'"
)


@pytest.fixture
def registry(library_url: URL) -> ConnectionRegistry:
    registry = ConnectionRegistry()
    registry.register("library", library_url, statement_timeout_seconds=5)
    return registry


@pytest.fixture
def service_factory(settings: Settings, registry: ConnectionRegistry):  # type: ignore[no-untyped-def]
    retrieval = RetrievalService(settings, registry)

    def make(*replies: str, **overrides: object) -> tuple[QueryService, ScriptedLLM]:
        llm = ScriptedLLM(*replies)
        return QueryService(settings.model_copy(update=overrides), registry, retrieval, llm), llm

    return make


@pytest.mark.anyio
async def test_read_runs_and_returns_rows(service_factory) -> None:  # type: ignore[no-untyped-def]
    service, llm = service_factory(f"```sql\n{GOOD_SQL};\n```")
    response = await service.ask(QUESTION, "library")
    assert response.status == "ok"
    assert response.columns == ["loans"]
    assert response.rows == [[2]]
    assert response.executed_sql is not None and "LIMIT 500" in response.executed_sql
    assert response.explanation == "Reads books and loans, computes COUNT."
    assert response.context is not None
    assert response.context.retrieval_mode == "keyword"
    assert {"books", "loans"} <= set(response.context.tables)
    # The value hint reached the prompt.
    assert "books.title = 'The Dispossessed'" in llm.prompts[0][1]


@pytest.mark.anyio
async def test_database_error_triggers_one_repair(service_factory) -> None:  # type: ignore[no-untyped-def]
    service, llm = service_factory("SELECT COUNT(*) FROM loan", GOOD_SQL)
    response = await service.ask(QUESTION, "library")
    assert response.status == "ok"
    assert [a.outcome for a in response.attempts] == ["database_error", "ok"]
    assert "no such table: loan" in llm.prompts[1][1]


@pytest.mark.anyio
async def test_gives_up_after_repair_budget(service_factory) -> None:  # type: ignore[no-untyped-def]
    service, _ = service_factory("SELECT x FROM loan", "SELECT y FROM loan")
    response = await service.ask(QUESTION, "library")
    assert response.status == "error"
    assert len(response.attempts) == 2
    assert response.message is not None and "no such table" in response.message


@pytest.mark.anyio
async def test_writes_are_not_run(service_factory, library_url: URL) -> None:  # type: ignore[no-untyped-def]
    service, _ = service_factory("DELETE FROM loans")
    response = await service.ask("Delete every loan", "library")
    assert response.status == "needs_approval"
    assert response.rows == []
    assert response.sql is not None and response.sql.startswith("DELETE")
    # Nothing was deleted.
    check, _ = service_factory("SELECT COUNT(*) FROM loans")
    assert (await check.ask("count loans", "library")).rows == [[3]]


@pytest.mark.anyio
async def test_unsafe_sql_is_repaired_or_rejected(service_factory) -> None:  # type: ignore[no-untyped-def]
    service, llm = service_factory("SELECT 1; DROP TABLE loans", GOOD_SQL)
    response = await service.ask(QUESTION, "library")
    assert response.status == "ok"
    assert response.attempts[0].outcome == "rejected"
    assert "Not allowed" in llm.prompts[1][1]

    service, _ = service_factory("SELECT 1; DROP TABLE loans", llm_max_repair_attempts=0)
    response = await service.ask(QUESTION, "library")
    assert response.status == "rejected"


@pytest.mark.anyio
async def test_debug_includes_prompt_and_raw_reply(service_factory) -> None:  # type: ignore[no-untyped-def]
    service, _ = service_factory(GOOD_SQL)
    response = await service.ask(QUESTION, "library", debug=True)
    assert response.debug is not None
    assert response.debug.user_prompt.endswith(f"Question: {QUESTION}\nSQL:")
    assert response.debug.raw_responses == [GOOD_SQL]


@pytest.mark.anyio
async def test_examples_file_is_used(settings: Settings, registry: ConnectionRegistry) -> None:
    examples_dir = Path(settings.examples_dir)
    examples_dir.mkdir(parents=True)
    (examples_dir / "library.toml").write_text(
        '[[example]]\nquestion = "How many authors?"\nsql = "SELECT COUNT(*) FROM authors"\n',
        encoding="utf-8",
    )
    llm = ScriptedLLM("SELECT COUNT(*) FROM authors")
    service = QueryService(settings, registry, RetrievalService(settings, registry), llm)
    response = await service.ask("How many authors are there?", "library")
    assert response.context is not None
    assert response.context.examples == ["How many authors?"]
    assert "Question: How many authors?\nSQL:\nSELECT COUNT(*) FROM authors" in llm.prompts[0][1]
