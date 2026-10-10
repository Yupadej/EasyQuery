"""The demo data must be deterministic and internally consistent."""

from collections import Counter
from datetime import date

import pytest

from seed.facts import example_questions, units_sold_by_day
from seed.generate import END_DATE, START_DATE, Dataset, fingerprint, generate

SMALL = 0.05


@pytest.fixture(scope="module")
def dataset() -> Dataset:
    return generate(random_seed=7, scale=SMALL)


def test_same_seed_same_data(dataset: Dataset) -> None:
    assert fingerprint(generate(random_seed=7, scale=SMALL)) == fingerprint(dataset)


def test_different_seed_different_data(dataset: Dataset) -> None:
    assert fingerprint(generate(random_seed=8, scale=SMALL)) != fingerprint(dataset)


def test_ids_are_sequential(dataset: Dataset) -> None:
    for table, rows in dataset.items():
        assert [r["id"] for r in rows] == list(range(1, len(rows) + 1)), table


def test_foreign_keys_resolve(dataset: Dataset) -> None:
    ids = {table: {r["id"] for r in rows} for table, rows in dataset.items()}
    for p in dataset["products"]:
        assert p["brand_id"] in ids["brands"]
        assert p["category_id"] in ids["categories"]
    for v in dataset["product_variants"]:
        assert v["product_id"] in ids["products"]
    for o in dataset["orders"]:
        assert o["customer_id"] in ids["customers"]
    for i in dataset["order_items"]:
        assert i["order_id"] in ids["orders"]
        assert i["variant_id"] in ids["product_variants"]
    for r in dataset["reviews"]:
        assert r["product_id"] in ids["products"]
        assert r["customer_id"] in ids["customers"]


def test_products_point_at_subcategories(dataset: Dataset) -> None:
    parents = {c["id"]: c["parent_id"] for c in dataset["categories"]}
    assert all(parents[p["category_id"]] is not None for p in dataset["products"])


def test_money_adds_up(dataset: Dataset) -> None:
    items_by_order: dict[int, list[dict[str, object]]] = {}
    for item in dataset["order_items"]:
        assert item["line_total"] == item["quantity"] * item["unit_price"] - item["discount_amount"]
        items_by_order.setdefault(item["order_id"], []).append(item)
    for order in dataset["orders"]:
        items = items_by_order[order["id"]]
        assert order["subtotal"] == sum(i["quantity"] * i["unit_price"] for i in items)  # type: ignore[operator]
        assert order["discount_total"] == sum(i["discount_amount"] for i in items)  # type: ignore[misc]
        expected = order["subtotal"] - order["discount_total"] + order["shipping_cost"]
        assert order["total_amount"] == expected


def test_orders_follow_signup_and_calendar(dataset: Dataset) -> None:
    signup = {c["id"]: c["signup_date"] for c in dataset["customers"]}
    for order in dataset["orders"]:
        ordered = order["order_date"].date()
        assert START_DATE <= ordered <= END_DATE
        assert signup[order["customer_id"]] <= ordered


def test_status_values_are_valid(dataset: Dataset) -> None:
    statuses = Counter(o["status"] for o in dataset["orders"])
    assert set(statuses) <= {"processing", "shipped", "delivered", "cancelled", "returned"}
    assert statuses.most_common(1)[0][0] == "delivered"


def test_example_questions_match_facts(dataset: Dataset) -> None:
    sold = units_sold_by_day(dataset, "Calvin Klein", "T-Shirts")
    question, answer = example_questions(dataset)[0]
    best_day, best_units = max(sold.items(), key=lambda kv: (kv[1], kv[0]))
    assert f"{best_day.year}" in question
    assert answer == f"{best_units} units"
    assert all(isinstance(d, date) for d in sold)
