"""Phase 2 against the real, seeded demo database (scripted LLM, real Postgres)."""

import os
import tomllib
from collections.abc import Iterator

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError

from app.core.config import REPO_ROOT, Settings
from app.db.introspection import SchemaInfo, introspect
from app.db.registry import DEMO_CONNECTION, ConnectionRegistry, build_registry
from app.services.executor import execute_read
from app.services.query import QueryService, RetrievalService
from app.services.retrieval import SchemaRetriever
from app.services.safety import classify, enforce_limit, render
from seed.config import SeedSettings
from seed.facts import units_sold_by_day
from seed.generate import generate
from tests.conftest import ScriptedLLM

pytestmark = pytest.mark.integration

EXAMPLES = tomllib.loads((REPO_ROOT / "examples" / "demo.toml").read_text(encoding="utf-8"))[
    "example"
]


@pytest.fixture(scope="module")
def demo_settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    return Settings(
        app_env="test",
        embedding_model="",
        data_dir=tmp_path_factory.mktemp("data"),
        examples_dir=REPO_ROOT / "examples",
    )


@pytest.fixture(scope="module")
def registry(demo_settings: Settings) -> Iterator[ConnectionRegistry]:
    registry = build_registry(demo_settings)
    try:
        execute_read(registry.engine(DEMO_CONNECTION), "SELECT 1 FROM brands LIMIT 1", row_limit=1)
    except Exception:  # noqa: BLE001
        registry.dispose_all()
        message = "Demo database not reachable or not seeded (run `task seed`)."
        if os.environ.get("EASYQUERY_REQUIRE_DB") == "1":
            pytest.fail(message)
        pytest.skip(message)
    yield registry
    registry.dispose_all()


@pytest.fixture(scope="module")
def engine(registry: ConnectionRegistry) -> Engine:
    return registry.engine(DEMO_CONNECTION)


@pytest.fixture(scope="module")
def schema(engine: Engine) -> SchemaInfo:
    return introspect(engine)


@pytest.mark.parametrize("example", EXAMPLES, ids=[e["question"][:40] for e in EXAMPLES])
def test_every_example_is_a_valid_read(engine: Engine, example: dict[str, str]) -> None:
    verdict = classify(example["sql"], "postgres")
    assert verdict.is_read, verdict.reason
    assert verdict.statement is not None
    sql = render(enforce_limit(verdict.statement, 500), "postgres")
    execute_read(engine, sql, row_limit=500)  # raises on any database error


def test_introspection_reads_comments_and_values(schema: SchemaInfo) -> None:
    assert set(schema.table_names()) >= {"brands", "orders", "order_items", "products"}
    brands = schema.table("brands")
    name = next(c for c in brands.columns if c.name == "name")
    assert "Calvin Klein" in name.sample_values
    assert brands.comment
    email = next(c for c in schema.table("customers").columns if c.name == "email")
    assert email.sample_values == ()
    assert ("brand_id", "brands", "id") in schema.table("products").foreign_keys()


@pytest.mark.parametrize(
    ("question", "must_include"),
    [
        (
            "How many Calvin Klein t-shirts were sold on November 28, 2025?",
            {"brands", "categories", "products", "product_variants", "order_items", "orders"},
        ),
        ("Which customers from Phoenix spent the most?", {"customers", "orders"}),
        ("average rating of Nike sneakers", {"brands", "categories", "products", "reviews"}),
        ("How many orders were cancelled last month?", {"orders"}),
    ],
)
def test_retrieval_picks_the_right_tables(
    schema: SchemaInfo, question: str, must_include: set[str]
) -> None:
    retriever = SchemaRetriever(DEMO_CONNECTION, schema, [], embedder=None, store=None)
    assert must_include <= set(retriever.retrieve(question).table_names())


@pytest.mark.anyio
async def test_pipeline_answers_the_calvin_klein_question(
    demo_settings: Settings, registry: ConnectionRegistry
) -> None:
    seed = SeedSettings()
    sold = units_sold_by_day(
        generate(seed.seed_random_seed, seed.seed_scale), "Calvin Klein", "T-Shirts"
    )
    day, units = max(sold.items(), key=lambda kv: (kv[1], kv[0]))
    # Reuse the first example's SQL with the date swapped in, as a well-behaved model would.
    llm = ScriptedLLM(EXAMPLES[0]["sql"].replace("2025-03-03", day.isoformat()))
    service = QueryService(demo_settings, registry, RetrievalService(demo_settings, registry), llm)
    response = await service.ask(
        f"How many Calvin Klein t-shirts were sold on {day:%B} {day.day}, {day.year}?",
        DEMO_CONNECTION,
    )
    assert response.status == "ok", response.message
    assert response.rows == [[units]]
    assert "brands.name = 'Calvin Klein'" in llm.prompts[0][1]


def test_reader_cannot_bypass_safety(engine: Engine) -> None:
    with engine.connect() as conn, pytest.raises(DBAPIError):
        conn.exec_driver_sql("DELETE FROM order_items")


def test_unreachable_database_reports_clean_error() -> None:
    settings = Settings(app_env="test", demo_db_port=1, embedding_model="")
    registry = build_registry(settings)
    with pytest.raises(OperationalError):
        registry.engine(DEMO_CONNECTION).connect()
    registry.dispose_all()
