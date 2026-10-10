"""Checks against a real, seeded demo database.

Skipped automatically when the database is unreachable. Run ``task seed`` first.
"""

import os
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError

from app.core.config import Settings
from app.db.registry import DEMO_CONNECTION, build_registry
from seed.config import SeedSettings
from seed.facts import units_sold_by_day
from seed.generate import generate
from tests.conftest import ollama_transport

pytestmark = pytest.mark.integration

CK_TEES_ON = text(
    """
    SELECT COALESCE(SUM(oi.quantity), 0)
    FROM order_items oi
    JOIN orders o ON o.id = oi.order_id
    JOIN product_variants v ON v.id = oi.variant_id
    JOIN products p ON p.id = v.product_id
    JOIN brands b ON b.id = p.brand_id
    JOIN categories c ON c.id = p.category_id
    WHERE b.name = 'Calvin Klein' AND c.name = 'T-Shirts'
      AND o.status <> 'cancelled' AND o.order_date::date = :day
    """
)


@pytest.fixture(scope="module")
def env_settings() -> Settings:
    return Settings(app_env="test")


@pytest.fixture(scope="module")
def reader(env_settings: Settings) -> Iterator[Engine]:
    registry = build_registry(env_settings)
    engine = registry.engine(DEMO_CONNECTION)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM brands LIMIT 1"))
    except (OperationalError, DBAPIError):
        registry.dispose_all()
        message = "Demo database not reachable or not seeded (run `task seed`)."
        if os.environ.get("EASYQUERY_REQUIRE_DB") == "1":
            pytest.fail(message)
        pytest.skip(message)
    yield engine
    registry.dispose_all()


def test_all_tables_exist(reader: Engine) -> None:
    with reader.connect() as conn:
        tables = set(
            conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")
            ).scalars()
        )
    assert {
        "brands",
        "categories",
        "products",
        "product_variants",
        "customers",
        "orders",
        "order_items",
        "reviews",
    } <= tables


def test_tables_have_comments_for_retrieval(reader: Engine) -> None:
    with reader.connect() as conn:
        comment = conn.execute(text("SELECT obj_description('orders'::regclass)")).scalar()
    assert comment


def test_reader_cannot_write(reader: Engine) -> None:
    with reader.connect() as conn, pytest.raises(DBAPIError, match="read-only"):
        conn.execute(text("DELETE FROM brands"))


def test_reader_lacks_write_privileges_even_in_read_write_tx(env_settings: Settings) -> None:
    # Bypass the app's read-only session option to prove the role itself is locked down.
    engine = create_engine(env_settings.demo_db_reader_url())
    try:
        with engine.connect() as conn:
            conn.execute(text("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE"))
            conn.commit()  # the next transaction starts READ WRITE
            with pytest.raises(DBAPIError, match="permission denied"):
                conn.execute(
                    text(
                        "INSERT INTO brands (name, country, founded_year, tier) "
                        "VALUES ('x', 'US', 2000, 'mass')"
                    )
                )
    except OperationalError:
        pytest.skip("Demo database not reachable.")
    finally:
        engine.dispose()


def test_statement_timeout_is_enforced(reader: Engine) -> None:
    with reader.connect() as conn:
        timeout = conn.execute(text("SHOW statement_timeout")).scalar()
    assert timeout in {"10s", "10000ms"}


def test_sql_matches_generator_facts(reader: Engine) -> None:
    seed_settings = SeedSettings()
    dataset = generate(seed_settings.seed_random_seed, seed_settings.seed_scale)
    sold = units_sold_by_day(dataset, "Calvin Klein", "T-Shirts")
    best_day, best_units = max(sold.items(), key=lambda kv: (kv[1], kv[0]))
    with reader.connect() as conn:
        assert conn.execute(CK_TEES_ON, {"day": best_day}).scalar() == best_units


def test_readiness_endpoint_with_real_database(
    make_client: Callable[..., TestClient], env_settings: Settings, reader: Engine
) -> None:
    client = make_client(env_settings, transport=ollama_transport([env_settings.ollama_model]))
    response = client.get("/api/health/ready")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ready"
