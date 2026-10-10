"""Known answers computed straight from the generated rows, without SQL.

The seed command prints these as example questions, and the Phase 5 eval suite can use
them as ground truth for NL to SQL accuracy.
"""

from collections import Counter
from datetime import date

from seed.generate import Dataset


def units_sold_by_day(dataset: Dataset, brand: str, category: str) -> Counter[date]:
    """Count units sold per day for one brand and subcategory, excluding cancelled orders.

    Args:
        dataset: Generated dataset.
        brand: Brand name, e.g. ``"Calvin Klein"``.
        category: Subcategory name, e.g. ``"T-Shirts"``.

    Returns:
        Units sold keyed by order date.
    """
    brand_id = next(b["id"] for b in dataset["brands"] if b["name"] == brand)
    category_id = next(c["id"] for c in dataset["categories"] if c["name"] == category)
    product_ids = {
        p["id"]
        for p in dataset["products"]
        if p["brand_id"] == brand_id and p["category_id"] == category_id
    }
    variant_ids = {v["id"] for v in dataset["product_variants"] if v["product_id"] in product_ids}
    order_dates = {
        o["id"]: o["order_date"].date() for o in dataset["orders"] if o["status"] != "cancelled"
    }
    sold: Counter[date] = Counter()
    for item in dataset["order_items"]:
        if item["variant_id"] in variant_ids and item["order_id"] in order_dates:
            sold[order_dates[item["order_id"]]] += item["quantity"]
    return sold


def example_questions(dataset: Dataset) -> list[tuple[str, str]]:
    """Return a few questions with their correct answers for this exact dataset."""
    ck_tees = units_sold_by_day(dataset, "Calvin Klein", "T-Shirts")
    best_day, best_units = max(ck_tees.items(), key=lambda kv: (kv[1], kv[0]))
    quiet_day = date(2025, 3, 14)
    orders = dataset["orders"]
    first, last = orders[0]["order_date"].date(), orders[-1]["order_date"].date()
    return [
        (
            f"How many Calvin Klein t-shirts were sold on {best_day:%B} {best_day.day}, "
            f"{best_day.year}?",
            f"{best_units} units",
        ),
        (
            f"How many Calvin Klein t-shirts were sold on {quiet_day:%B} {quiet_day.day}, "
            f"{quiet_day.year}?",
            f"{ck_tees.get(quiet_day, 0)} units",
        ),
        ("How many orders are there in total?", f"{len(orders)} orders ({first} to {last})"),
        ("How many brands does the store sell?", f"{len(dataset['brands'])} brands"),
    ]
