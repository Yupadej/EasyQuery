"""Demo clothing-store schema.

Table and column comments are written into Postgres (``COMMENT ON``). Easy Query's
introspection reads them in Phase 2 and feeds them to retrieval, so they are written for
someone who has never seen this database.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
)

metadata = MetaData()

MONEY = Numeric(10, 2)

brands = Table(
    "brands",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "name", String(80), nullable=False, unique=True, comment="Brand name, e.g. 'Calvin Klein'."
    ),
    Column(
        "country",
        String(2),
        nullable=False,
        comment="ISO 3166 country code of the brand's home country.",
    ),
    Column("founded_year", Integer, nullable=False, comment="Year the brand was founded."),
    Column(
        "tier",
        String(16),
        nullable=False,
        comment="Price positioning: 'mass', 'premium' or 'luxury'.",
    ),
    CheckConstraint("tier IN ('mass', 'premium', 'luxury')", name="ck_brands_tier"),
    comment="Clothing brands sold by the store. One row per brand.",
)

categories = Table(
    "categories",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "name",
        String(60),
        nullable=False,
        unique=True,
        comment="Category name, e.g. 'T-Shirts' or 'Tops'.",
    ),
    Column(
        "parent_id",
        Integer,
        ForeignKey("categories.id"),
        nullable=True,
        comment="Parent category. NULL for top-level departments such as 'Tops'; "
        "set for subcategories such as 'T-Shirts' (parent 'Tops').",
    ),
    comment="Two-level product taxonomy. Products always point at a subcategory "
    "(a row whose parent_id is not NULL).",
)

products = Table(
    "products",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "brand_id",
        Integer,
        ForeignKey("brands.id"),
        nullable=False,
        comment="Brand that makes the product.",
    ),
    Column(
        "category_id",
        Integer,
        ForeignKey("categories.id"),
        nullable=False,
        comment="Subcategory of the product, e.g. the 'T-Shirts' category.",
    ),
    Column(
        "name",
        String(120),
        nullable=False,
        comment="Product name without the brand, e.g. 'Essential Crew Neck T-Shirt'.",
    ),
    Column(
        "gender",
        String(8),
        nullable=False,
        comment="Target customer: 'men', 'women', 'unisex' or 'kids'.",
    ),
    Column(
        "material", String(40), nullable=False, comment="Main fabric or material, e.g. 'Cotton'."
    ),
    Column("base_price", MONEY, nullable=False, comment="List price in USD before any discount."),
    Column(
        "launched_on", Date, nullable=False, comment="Date the product was added to the catalog."
    ),
    Column("is_active", Boolean, nullable=False, comment="False when the product is discontinued."),
    CheckConstraint("gender IN ('men', 'women', 'unisex', 'kids')", name="ck_products_gender"),
    Index("ix_products_brand_id", "brand_id"),
    Index("ix_products_category_id", "category_id"),
    comment="Catalog of products. Sizes and colors live in product_variants.",
)

product_variants = Table(
    "product_variants",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "product_id",
        Integer,
        ForeignKey("products.id"),
        nullable=False,
        comment="Product this variant belongs to.",
    ),
    Column(
        "sku",
        String(32),
        nullable=False,
        unique=True,
        comment="Stock keeping unit, unique per size and color.",
    ),
    Column(
        "size",
        String(12),
        nullable=False,
        comment="Size label, e.g. 'M', '32x32', 'US 10' or 'One Size'.",
    ),
    Column("color", String(24), nullable=False, comment="Color name, e.g. 'Black'."),
    Column(
        "price", MONEY, nullable=False, comment="Current selling price in USD for this variant."
    ),
    Column("stock_quantity", Integer, nullable=False, comment="Units currently in the warehouse."),
    CheckConstraint("stock_quantity >= 0", name="ck_variants_stock"),
    Index("ix_product_variants_product_id", "product_id"),
    comment="Purchasable size and color combinations of a product. Order items point here, "
    "so join order_items -> product_variants -> products to get the product.",
)

customers = Table(
    "customers",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("first_name", String(40), nullable=False),
    Column("last_name", String(40), nullable=False),
    Column("email", String(120), nullable=False, unique=True),
    Column("city", String(60), nullable=False),
    Column(
        "state", String(40), nullable=False, comment="State or province, e.g. 'AZ' or 'Ontario'."
    ),
    Column("country", String(2), nullable=False, comment="ISO 3166 country code, e.g. 'US'."),
    Column("signup_date", Date, nullable=False, comment="Date the customer created an account."),
    Column(
        "loyalty_tier",
        String(10),
        nullable=False,
        comment="Loyalty program level: 'none', 'silver', 'gold' or 'platinum'.",
    ),
    comment="Registered shoppers. All data is fictional.",
)

orders = Table(
    "orders",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "customer_id",
        Integer,
        ForeignKey("customers.id"),
        nullable=False,
        comment="Customer who placed the order.",
    ),
    Column(
        "order_date",
        DateTime(timezone=False),
        nullable=False,
        comment="When the order was placed, store local time. Cast to date for daily totals.",
    ),
    Column(
        "status",
        String(12),
        nullable=False,
        comment="'processing', 'shipped', 'delivered', 'cancelled' or 'returned'. "
        "Sales figures usually exclude 'cancelled' orders.",
    ),
    Column(
        "channel",
        String(12),
        nullable=False,
        comment="Where the order was placed: 'web', 'mobile_app' or 'store'.",
    ),
    Column(
        "payment_method",
        String(16),
        nullable=False,
        comment="'credit_card', 'debit_card', 'paypal', 'apple_pay' or 'gift_card'.",
    ),
    Column(
        "subtotal",
        MONEY,
        nullable=False,
        comment="Sum of quantity * unit_price over the order's items.",
    ),
    Column("discount_total", MONEY, nullable=False, comment="Sum of item discounts."),
    Column(
        "shipping_cost",
        MONEY,
        nullable=False,
        comment="Shipping charged. 0 for store orders and orders over $75.",
    ),
    Column(
        "total_amount",
        MONEY,
        nullable=False,
        comment="subtotal - discount_total + shipping_cost, in USD.",
    ),
    CheckConstraint(
        "status IN ('processing', 'shipped', 'delivered', 'cancelled', 'returned')",
        name="ck_orders_status",
    ),
    Index("ix_orders_customer_id", "customer_id"),
    Index("ix_orders_order_date", "order_date"),
    comment="One row per checkout. Line items are in order_items.",
)

order_items = Table(
    "order_items",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "order_id",
        Integer,
        ForeignKey("orders.id"),
        nullable=False,
        comment="Order this line belongs to.",
    ),
    Column(
        "variant_id",
        Integer,
        ForeignKey("product_variants.id"),
        nullable=False,
        comment="Variant purchased. Join product_variants for product, size and color.",
    ),
    Column(
        "quantity",
        Integer,
        nullable=False,
        comment="Units purchased. 'Number sold' means SUM(quantity).",
    ),
    Column(
        "unit_price", MONEY, nullable=False, comment="Price per unit in USD at the time of sale."
    ),
    Column(
        "discount_amount", MONEY, nullable=False, comment="Discount applied to this line in USD."
    ),
    Column(
        "line_total",
        MONEY,
        nullable=False,
        comment="quantity * unit_price - discount_amount, in USD.",
    ),
    CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
    Index("ix_order_items_order_id", "order_id"),
    Index("ix_order_items_variant_id", "variant_id"),
    comment="Line items of each order: which variant, how many, and at what price.",
)

reviews = Table(
    "reviews",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "product_id",
        Integer,
        ForeignKey("products.id"),
        nullable=False,
        comment="Product reviewed.",
    ),
    Column(
        "customer_id",
        Integer,
        ForeignKey("customers.id"),
        nullable=False,
        comment="Customer who wrote the review.",
    ),
    Column("rating", Integer, nullable=False, comment="Star rating from 1 (worst) to 5 (best)."),
    Column("title", String(80), nullable=False, comment="Short review headline."),
    Column(
        "created_at",
        DateTime(timezone=False),
        nullable=False,
        comment="When the review was posted.",
    ),
    CheckConstraint("rating BETWEEN 1 AND 5", name="ck_reviews_rating"),
    Index("ix_reviews_product_id", "product_id"),
    comment="Product reviews written by customers after delivery.",
)

# Insert order that satisfies foreign keys.
LOAD_ORDER: tuple[Table, ...] = (
    brands,
    categories,
    products,
    product_variants,
    customers,
    orders,
    order_items,
    reviews,
)
