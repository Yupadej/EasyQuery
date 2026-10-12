"""NL to SQL accuracy with the real configured LLM (``task evals``).

Each case is a question plus a reference SQL query. The model's answer counts as correct
when its result contains the same values as the reference result (column names and
order of columns may differ). Skipped unless ``EASYQUERY_RUN_EVALS=1``.

Run it after changing prompts, retrieval, examples or the model, and compare the score.
"""

import os
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.core.config import Settings, get_settings
from app.db.registry import DEMO_CONNECTION, ConnectionRegistry, build_registry
from app.services.executor import execute_read
from app.services.llm import build_provider
from app.services.query import QueryService, RetrievalService

pytestmark = [
    pytest.mark.evals,
    pytest.mark.skipif(
        os.environ.get("EASYQUERY_RUN_EVALS") != "1",
        reason="Set EASYQUERY_RUN_EVALS=1 (task evals) to run the accuracy suite.",
    ),
]

CASES: list[tuple[str, str]] = [
    (
        "How many Calvin Klein t-shirts were sold on November 28, 2025?",
        """SELECT SUM(oi.quantity) FROM order_items oi JOIN orders o ON o.id = oi.order_id
           JOIN product_variants v ON v.id = oi.variant_id JOIN products p ON p.id = v.product_id
           JOIN brands b ON b.id = p.brand_id JOIN categories c ON c.id = p.category_id
           WHERE b.name = 'Calvin Klein' AND c.name = 'T-Shirts' AND o.status <> 'cancelled'
             AND o.order_date::date = DATE '2025-11-28'""",
    ),
    ("How many brands does the store sell?", "SELECT COUNT(*) FROM brands"),
    ("How many orders were cancelled?", "SELECT COUNT(*) FROM orders WHERE status = 'cancelled'"),
    (
        "How many customers live in Phoenix?",
        "SELECT COUNT(*) FROM customers WHERE city = 'Phoenix'",
    ),
    (
        "Which brand had the highest revenue in 2025?",
        """SELECT b.name FROM order_items oi JOIN orders o ON o.id = oi.order_id
           JOIN product_variants v ON v.id = oi.variant_id JOIN products p ON p.id = v.product_id
           JOIN brands b ON b.id = p.brand_id WHERE o.status <> 'cancelled'
             AND o.order_date >= DATE '2025-01-01' AND o.order_date < DATE '2026-01-01'
           GROUP BY b.name ORDER BY SUM(oi.line_total) DESC LIMIT 1""",
    ),
    (
        "How many orders were placed through the mobile app in December 2025?",
        """SELECT COUNT(*) FROM orders WHERE channel = 'mobile_app'
           AND order_date >= DATE '2025-12-01' AND order_date < DATE '2026-01-01'""",
    ),
    (
        "What is the average rating of Nike products?",
        """SELECT ROUND(AVG(r.rating), 2) FROM reviews r JOIN products p ON p.id = r.product_id
           JOIN brands b ON b.id = p.brand_id WHERE b.name = 'Nike'""",
    ),
    (
        "How many Levi's jeans variants are out of stock?",
        """SELECT COUNT(*) FROM product_variants v JOIN products p ON p.id = v.product_id
           JOIN brands b ON b.id = p.brand_id JOIN categories c ON c.id = p.category_id
           WHERE b.name = 'Levi''s' AND c.name = 'Jeans' AND v.stock_quantity = 0""",
    ),
]

_results: list[bool] = []


def _normalise(value: Any) -> Any:
    if isinstance(value, float | Decimal):
        return round(float(value), 2)
    if isinstance(value, str):
        return value.strip().lower()
    return value


def _values(rows: list[list[Any]]) -> set[Any]:
    return {_normalise(v) for row in rows for v in row}


@pytest.fixture(scope="module")
def registry() -> Iterator[ConnectionRegistry]:
    registry = build_registry(get_settings())
    yield registry
    registry.dispose_all()


@pytest.fixture(scope="module")
def retrieval(registry: ConnectionRegistry) -> RetrievalService:
    return RetrievalService(get_settings(), registry)


@pytest.mark.anyio
@pytest.mark.parametrize(("question", "reference_sql"), CASES, ids=[c[0][:45] for c in CASES])
async def test_question(
    question: str,
    reference_sql: str,
    registry: ConnectionRegistry,
    retrieval: RetrievalService,
) -> None:
    settings: Settings = get_settings()
    engine = registry.engine(DEMO_CONNECTION)
    expected = _values(execute_read(engine, reference_sql, row_limit=50).rows)
    async with httpx.AsyncClient() as client:
        service = QueryService(settings, registry, retrieval, build_provider(settings, client))
        response = await service.ask(question, DEMO_CONNECTION)
    ok = response.status == "ok" and expected <= _values(response.rows)
    _results.append(ok)
    assert ok, (
        f"\nQuestion: {question}\nStatus: {response.status} {response.message or ''}"
        f"\nModel SQL:\n{response.sql}\nGot: {response.rows[:5]}\nExpected values: {expected}"
    )


def test_zz_report_score() -> None:
    if _results:
        passed, total = sum(_results), len(_results)
        print(f"\nAccuracy: {passed}/{total} ({100 * passed / total:.0f}%)")
