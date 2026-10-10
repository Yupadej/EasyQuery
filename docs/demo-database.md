# Demo database

The demo is a fictional online clothing store in Postgres 16. Brand names are real so
questions read naturally; every product, price, customer and order is invented.

It exists to exercise Easy Query: multi-table joins, dates, money, statuses and a
category hierarchy. The app itself knows nothing about this schema.

## Schema

```mermaid
erDiagram
    brands ||--o{ products : makes
    categories ||--o{ products : classifies
    categories ||--o{ categories : "parent of"
    products ||--o{ product_variants : "comes in"
    products ||--o{ reviews : receives
    customers ||--o{ orders : places
    customers ||--o{ reviews : writes
    orders ||--|{ order_items : contains
    product_variants ||--o{ order_items : "sold as"
```

| Table | Rows (default seed) | What it holds |
| --- | ---: | --- |
| `brands` | 20 | Brand name, home country, founding year, price tier (`mass`, `premium`, `luxury`). |
| `categories` | 31 | 8 departments (`parent_id` is NULL) and 23 subcategories. |
| `products` | 441 | Catalog. Name without brand, gender, material, list price, launch date. |
| `product_variants` | 7,434 | Size and color combinations with SKU, price and stock. |
| `customers` | 3,000 | Name, email, city, state, country, signup date, loyalty tier. |
| `orders` | 21,621 | Checkout header: date, status, channel, payment method, totals. |
| `order_items` | 41,857 | Line items: variant, quantity, unit price, discount. |
| `reviews` | 4,307 | 1 to 5 star ratings with a short title. |

Every table and column has a description stored as a Postgres comment
(`COMMENT ON ...`). Easy Query reads these to understand the schema.

### Category tree

| Department | Subcategories |
| --- | --- |
| Tops | T-Shirts, Shirts, Polos, Sweaters, Hoodies & Sweatshirts |
| Bottoms | Jeans, Trousers, Shorts |
| Dresses & Skirts | Skirts, Dresses |
| Outerwear | Jackets, Coats |
| Activewear | Leggings, Track Pants, Sports Bras |
| Underwear & Socks | Underwear, Socks |
| Footwear | Sneakers, Boots, Sandals |
| Accessories | Belts, Hats, Bags |

Products always point at a subcategory. To ask about a whole department, join
`categories` to itself on `parent_id`.

### Things worth knowing when writing SQL

- **Units sold** is `SUM(order_items.quantity)`, not a count of rows.
- **Product of a sale:** `order_items -> product_variants -> products`.
- **Sales usually exclude cancelled orders:** `orders.status <> 'cancelled'`.
- **Daily figures:** `orders.order_date` is a timestamp; use `order_date::date`.
- **Money** is `NUMERIC(10,2)` in USD. `orders.total_amount` is
  `subtotal - discount_total + shipping_cost`.

## The data

- Orders run from **2024-01-01 to 2026-09-30**, about 20 a day, growing 20% a year.
- November and December are busier; Black Friday and Cyber Monday are about 3x a
  normal day. Weekends are busier than weekdays.
- Status mix: about 86% `delivered`, 7% `returned`, 6% `cancelled`; the most recent
  days are still `processing` or `shipped`.
- Some brands and categories sell much more than others, so "top sellers" questions
  have clear answers.

### Deterministic by design

The generator uses one random seed and a fixed calendar. The same `SEED_RANDOM_SEED` and
`SEED_SCALE` produce identical rows on every machine, which `task seed` confirms by
printing a fingerprint. With the defaults (`42`, `1.0`) the fingerprint is
`61fab9f162d92579`.

## Questions to try

With the default seed, these have known answers (`task seed` prints them):

| Question | Answer |
| --- | --- |
| How many Calvin Klein t-shirts were sold on November 28, 2025? | 12 units |
| How many Calvin Klein t-shirts were sold on March 14, 2025? | 3 units |
| How many orders are there in total? | 21,621 |
| How many brands does the store sell? | 20 |

Some open-ended ones:

- Which 5 brands had the highest revenue in 2025?
- What were total sales by month for Nike sneakers last year?
- Which products have an average rating below 3?
- How many customers in Arizona placed an order in December 2025?
- What share of orders came through the mobile app?

## Access control

`task seed` creates the login Easy Query uses to run generated SQL, `easyquery_reader`
by default. It:

- can connect and `SELECT` from the demo tables, and nothing else;
- has `default_transaction_read_only = on`, so every session starts read-only;
- has `statement_timeout` set to `QUERY_TIMEOUT_SECONDS`;
- cannot create tables, temporary tables or roles.

The owner account (`easyquery_admin`) is used only by the seed command.

## Reseeding

```bash
task seed                    # drop and recreate everything with settings from .env
task seed -- --scale 0.1     # tiny dataset for quick experiments
task seed -- --dry-run       # generate and summarise only, no database
```
