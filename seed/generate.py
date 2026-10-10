"""Deterministic data generator for the demo clothing store.

Everything comes from one ``random.Random(seed)`` and a fixed calendar
(2024-01-01 to 2026-09-30), so the same seed and scale always produce identical rows on
every machine. That makes demo answers and eval expectations reproducible.

Nothing here touches a database; ``seed.load`` inserts the rows.
"""

import bisect
import hashlib
import json
import math
import random
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import accumulate
from typing import Any

from seed.catalog import (
    BRANDS,
    CITIES,
    COLORS,
    DEPARTMENTS,
    FIRST_NAMES,
    LAST_NAMES,
    REVIEW_TITLES,
    STYLE_ADJECTIVES,
    SUBCATEGORIES,
    TIER_PRICE_FACTOR,
)

Row = dict[str, Any]
Dataset = dict[str, list[Row]]

START_DATE = date(2024, 1, 1)
END_DATE = date(2026, 9, 30)
CUSTOMER_SIGNUP_START = date(2023, 1, 1)

BASE_CUSTOMERS = 3000
BASE_ORDERS_PER_DAY = 15.5

MONTH_SEASONALITY = {
    1: 0.8,
    2: 0.75,
    3: 0.9,
    4: 0.95,
    5: 1.0,
    6: 0.95,
    7: 0.95,
    8: 1.05,
    9: 0.95,
    10: 1.0,
    11: 1.45,
    12: 1.75,
}
DENIM_COLORS = ("Dark Wash", "Mid Wash", "Light Wash", "Black")
CENT = Decimal("0.01")


def money(value: float | Decimal) -> Decimal:
    """Round to cents the way a till does (half up)."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _poisson(rng: random.Random, lam: float) -> int:
    """Draw from a Poisson distribution using only ``rng`` (Knuth's method)."""
    if lam <= 0:
        return 0
    if lam > 60:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    threshold = math.exp(-lam)
    count, product = 0, rng.random()
    while product > threshold:
        count += 1
        product *= rng.random()
    return count


def _black_friday(year: int) -> date:
    """Return the fourth Friday of November."""
    first = date(year, 11, 1)
    first_friday = first + timedelta(days=(4 - first.weekday()) % 7)
    return first_friday + timedelta(weeks=3)


def _day_rate(day: date, scale: float) -> float:
    rate = BASE_ORDERS_PER_DAY * scale * MONTH_SEASONALITY[day.month]
    if day.weekday() >= 5:
        rate *= 1.2
    rate *= 1 + 0.2 * (day - START_DATE).days / 365
    black_friday = _black_friday(day.year)
    if day == black_friday or day == black_friday + timedelta(days=3):
        rate *= 3.0
    return rate


def _brands_and_categories() -> tuple[list[Row], list[Row], dict[str, int]]:
    brand_rows = [
        {
            "id": i,
            "name": b.name,
            "country": b.country,
            "founded_year": b.founded_year,
            "tier": b.tier,
        }
        for i, b in enumerate(BRANDS, start=1)
    ]
    category_rows: list[Row] = []
    category_ids: dict[str, int] = {}
    for name in DEPARTMENTS:
        category_ids[name] = len(category_rows) + 1
        category_rows.append({"id": category_ids[name], "name": name, "parent_id": None})
    for sub in SUBCATEGORIES:
        category_ids[sub.name] = len(category_rows) + 1
        category_rows.append(
            {"id": category_ids[sub.name], "name": sub.name, "parent_id": category_ids[sub.parent]}
        )
    return brand_rows, category_rows, category_ids


def _catalog(
    rng: random.Random, category_ids: dict[str, int]
) -> tuple[list[Row], list[Row], dict[int, float], dict[int, int]]:
    """Build products and variants. Returns rows plus variant weights and variant->product."""
    subcategories = {s.name: s for s in SUBCATEGORIES}
    products: list[Row] = []
    variants: list[Row] = []
    variant_weight: dict[int, float] = {}
    variant_product: dict[int, int] = {}

    for brand_id, brand in enumerate(BRANDS, start=1):
        brand_code = "".join(ch for ch in brand.name.upper() if ch.isalnum())[:3]
        for category_name in brand.categories:
            sub = subcategories[category_name]
            styles = rng.sample(sub.styles, k=min(rng.randint(2, 4), len(sub.styles)))
            for style in styles:
                product_id = len(products) + 1
                low, high = sub.price_range
                raw_price = rng.uniform(low, high) * TIER_PRICE_FACTOR[brand.tier]
                base_price = money(max(9.99, math.floor(raw_price) + 0.99))
                launched_on = (
                    START_DATE - timedelta(days=rng.randint(30, 900))
                    if rng.random() < 0.8
                    else START_DATE
                    + timedelta(days=rng.randint(0, (END_DATE - START_DATE).days - 30))
                )
                material = rng.choice(sub.materials)
                products.append(
                    {
                        "id": product_id,
                        "brand_id": brand_id,
                        "category_id": category_ids[sub.name],
                        "name": f"{rng.choice(STYLE_ADJECTIVES)} {style}",
                        "gender": rng.choice(sub.genders),
                        "material": material,
                        "base_price": base_price,
                        "launched_on": launched_on,
                        "is_active": rng.random() < 0.93,
                    }
                )
                popularity = brand.popularity * sub.popularity * rng.lognormvariate(0, 0.6)
                color_pool = DENIM_COLORS if "Denim" in material else COLORS
                colors = rng.sample(color_pool, k=min(rng.randint(2, 4), len(color_pool)))
                for color in colors:
                    for size in sub.sizes:
                        variant_id = len(variants) + 1
                        size_weight = 1.6 if size in ("M", "L", "32x32", "US 9", "US 10") else 1.0
                        variants.append(
                            {
                                "id": variant_id,
                                "product_id": product_id,
                                "sku": f"{brand_code}-{product_id:04d}-{variant_id:05d}",
                                "size": size,
                                "color": color,
                                "price": base_price,
                                "stock_quantity": 0 if rng.random() < 0.07 else rng.randint(1, 150),
                            }
                        )
                        variant_weight[variant_id] = popularity * size_weight / len(colors)
                        variant_product[variant_id] = product_id
    return products, variants, variant_weight, variant_product


def _customers(rng: random.Random, scale: float) -> list[Row]:
    count = max(50, round(BASE_CUSTOMERS * scale))
    span = (END_DATE - CUSTOMER_SIGNUP_START).days
    city_weights = [c[3] for c in CITIES]
    signups = sorted(
        CUSTOMER_SIGNUP_START + timedelta(days=int(span * rng.random() ** 1.3))
        for _ in range(count)
    )
    rows: list[Row] = []
    for customer_id, signup in enumerate(signups, start=1):
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        city, state, country, _ = rng.choices(CITIES, weights=city_weights)[0]
        rows.append(
            {
                "id": customer_id,
                "first_name": first,
                "last_name": last,
                "email": f"{first}.{last}.{customer_id}@example.com".lower(),
                "city": city,
                "state": state,
                "country": country,
                "signup_date": signup,
                "loyalty_tier": rng.choices(
                    ("none", "silver", "gold", "platinum"), weights=(60, 25, 11, 4)
                )[0],
            }
        )
    return rows


def _order_status(rng: random.Random, day: date) -> str:
    age = (END_DATE - day).days
    if age <= 2:
        return rng.choices(("processing", "shipped"), weights=(70, 30))[0]
    if age <= 7:
        return rng.choices(("shipped", "delivered", "cancelled"), weights=(55, 40, 5))[0]
    return rng.choices(("delivered", "returned", "cancelled"), weights=(87, 7, 6))[0]


def _order_time(rng: random.Random, day: date) -> datetime:
    hour = rng.choices(
        range(24),
        weights=(1, 1, 1, 1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 8, 7, 7, 7, 8, 9, 10, 10, 8, 5, 2),
    )[0]
    return datetime.combine(day, time(hour, rng.randrange(60), rng.randrange(60)))


def generate(random_seed: int = 42, scale: float = 1.0) -> Dataset:
    """Generate the full demo dataset.

    Args:
        random_seed: Seed for the single random generator. Same seed, same data.
        scale: Multiplier for customers and orders. The catalog size does not scale.

    Returns:
        Mapping of table name to rows (dicts keyed by column name), in load order.
    """
    rng = random.Random(random_seed)  # noqa: S311 - demo data, not security
    brands, categories, category_ids = _brands_and_categories()
    products, variants, variant_weight, variant_product = _catalog(rng, category_ids)
    customers = _customers(rng, scale)
    signup_dates = [c["signup_date"] for c in customers]
    launch_by_product = {p["id"]: p["launched_on"] for p in products}
    product_quality = {p["id"]: rng.gauss(0, 0.8) for p in products}

    orders: list[Row] = []
    items: list[Row] = []
    reviews: list[Row] = []

    available: list[int] = []
    cumulative: list[float] = []
    last_available_count = -1

    day = START_DATE
    while day <= END_DATE:
        # Recompute the sellable catalog only when a product launches.
        launched = [v for v in variant_weight if launch_by_product[variant_product[v]] <= day]
        if len(launched) != last_available_count:
            available = launched
            cumulative = list(accumulate(variant_weight[v] for v in available))
            last_available_count = len(launched)

        eligible_customers = bisect.bisect_right(signup_dates, day)
        holiday = day.month in (11, 12)
        for _ in range(_poisson(rng, _day_rate(day, scale))):
            if eligible_customers == 0:
                break
            order_id = len(orders) + 1
            customer_id = rng.randrange(eligible_customers) + 1
            ordered_at = _order_time(rng, day)
            status = _order_status(rng, day)
            channel = rng.choices(("web", "mobile_app", "store"), weights=(55, 30, 15))[0]

            lines: dict[int, int] = {}
            for _ in range(rng.choices((1, 2, 3, 4, 5), weights=(45, 30, 15, 7, 3))[0]):
                variant_id = rng.choices(available, cum_weights=cumulative)[0]
                quantity = rng.choices((1, 2, 3), weights=(85, 12, 3))[0]
                lines[variant_id] = lines.get(variant_id, 0) + quantity

            subtotal = discount_total = Decimal(0)
            for variant_id, quantity in lines.items():
                unit_price = variants[variant_id - 1]["price"]
                gross = unit_price * quantity
                discount = Decimal(0)
                if rng.random() < (0.35 if holiday else 0.15):
                    discount = money(gross * Decimal(str(rng.choice((0.1, 0.15, 0.2, 0.25, 0.3)))))
                subtotal += gross
                discount_total += discount
                items.append(
                    {
                        "id": len(items) + 1,
                        "order_id": order_id,
                        "variant_id": variant_id,
                        "quantity": quantity,
                        "unit_price": unit_price,
                        "discount_amount": discount,
                        "line_total": gross - discount,
                    }
                )
                if status == "delivered" and rng.random() < 0.12:
                    product_id = variant_product[variant_id]
                    reviewed_at = ordered_at + timedelta(
                        days=rng.randint(3, 40), hours=rng.randint(0, 23)
                    )
                    if reviewed_at.date() <= END_DATE:
                        score = 3.9 + product_quality[product_id] + rng.gauss(0, 0.9)
                        rating = min(5, max(1, round(score)))
                        reviews.append(
                            {
                                "id": len(reviews) + 1,
                                "product_id": product_id,
                                "customer_id": customer_id,
                                "rating": rating,
                                "title": rng.choice(REVIEW_TITLES[rating]),
                                "created_at": reviewed_at,
                            }
                        )

            net = subtotal - discount_total
            shipping = Decimal(0) if channel == "store" or net >= 75 else Decimal("6.99")
            orders.append(
                {
                    "id": order_id,
                    "customer_id": customer_id,
                    "order_date": ordered_at,
                    "status": status,
                    "channel": channel,
                    "payment_method": rng.choices(
                        ("credit_card", "debit_card", "paypal", "apple_pay", "gift_card"),
                        weights=(45, 20, 18, 14, 3),
                    )[0],
                    "subtotal": subtotal,
                    "discount_total": discount_total,
                    "shipping_cost": shipping,
                    "total_amount": net + shipping,
                }
            )
        day += timedelta(days=1)

    # Reviews were created in order-date order; sort by posting time for realism.
    reviews.sort(key=lambda r: (r["created_at"], r["id"]))
    for new_id, review in enumerate(reviews, start=1):
        review["id"] = new_id

    return {
        "brands": brands,
        "categories": categories,
        "products": products,
        "product_variants": variants,
        "customers": customers,
        "orders": orders,
        "order_items": items,
        "reviews": reviews,
    }


def fingerprint(dataset: Dataset) -> str:
    """Return a short SHA-256 of the dataset, to confirm two runs match."""
    digest = hashlib.sha256()
    for table, rows in dataset.items():
        digest.update(table.encode())
        digest.update(json.dumps(rows, default=str, sort_keys=True).encode())
    return digest.hexdigest()[:16]
