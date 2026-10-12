from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from app.core.config import Settings
from app.main import create_app
from app.services.llm import Completion


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio only."""
    return "asyncio"


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every Easy Query setting from the environment.

    Docker Compose sets some of them (for example DEMO_DB_PORT=5432), which would
    otherwise leak into tests that check defaults.
    """
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture
def settings(clean_env: None, tmp_path: Path) -> Settings:
    """Settings that ignore .env and the environment, so unit tests are reproducible.

    Embeddings are off (no model download) and data goes to a temporary folder.
    """
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="test",
        embedding_model="",
        data_dir=tmp_path / "data",
        examples_dir=tmp_path / "examples",
    )


class ScriptedLLM:
    """Stand-in LLM that replies with pre-written answers and records prompts."""

    name = "scripted / test"

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[tuple[str, str]] = []

    async def complete(self, system: str, user: str) -> Completion:
        self.prompts.append((system, user))
        if not self.replies:
            raise AssertionError("ScriptedLLM ran out of replies")
        return Completion(text=self.replies.pop(0), model="scripted")


LIBRARY_DDL = [
    "CREATE TABLE authors (id INTEGER PRIMARY KEY, name VARCHAR(80) NOT NULL, "
    "country VARCHAR(40) NOT NULL)",
    "CREATE TABLE books (id INTEGER PRIMARY KEY, title VARCHAR(120) NOT NULL, "
    "genre VARCHAR(30) NOT NULL, author_id INTEGER NOT NULL REFERENCES authors(id))",
    "CREATE TABLE loans (id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id), "
    "borrowed_on DATE NOT NULL, member_email VARCHAR(80) NOT NULL)",
    "INSERT INTO authors VALUES (1, 'Ursula Le Guin', 'USA'), (2, 'Chinua Achebe', 'Nigeria')",
    "INSERT INTO books VALUES (1, 'The Dispossessed', 'Science Fiction', 1), "
    "(2, 'A Wizard of Earthsea', 'Fantasy', 1), (3, 'Things Fall Apart', 'Literary Fiction', 2)",
    "INSERT INTO loans VALUES (1, 1, '2025-01-05', 'a@example.com'), "
    "(2, 1, '2025-02-10', 'b@example.com'), (3, 3, '2025-02-11', 'a@example.com')",
]


@pytest.fixture
def library_url(tmp_path: Path) -> URL:
    """A small SQLite database unrelated to the demo, to prove nothing is demo-specific."""
    url = URL.create("sqlite", database=str(tmp_path / "library.db"))
    engine = create_engine(url)
    with engine.begin() as conn:
        for statement in LIBRARY_DDL:
            conn.exec_driver_sql(statement)
    engine.dispose()
    return url


def ollama_transport(models: list[str], status_code: int = 200) -> httpx.MockTransport:
    """Fake Ollama /api/tags endpoint."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(status_code, json={"models": [{"name": m} for m in models]})

    return httpx.MockTransport(handler)


@pytest.fixture
def make_client(settings: Settings) -> Iterator[Callable[..., TestClient]]:
    """Build a TestClient with an optional fake LLM transport."""
    clients: list[TestClient] = []

    def factory(
        app_settings: Settings | None = None, transport: httpx.MockTransport | None = None
    ) -> TestClient:
        app = create_app(app_settings or settings)
        client = TestClient(app)
        client.__enter__()  # run the lifespan
        if transport is not None:
            app.state.http_client = httpx.AsyncClient(transport=transport)
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.__exit__(None, None, None)
