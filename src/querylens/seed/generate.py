"""Deterministic generator for the QueryLens sample business database.

`generate` is pure: the same seed always produces the same rows, and no
database is needed. `load` writes the rows with COPY. The CLI runs both and
writes a ground-truth file describing the planted patterns, which tests and
evals use as the answer key.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import random
from dataclasses import dataclass
from pathlib import Path

import psycopg
from faker import Faker
from psycopg import sql

DEFAULT_DSN = "postgresql://querylens:querylens@localhost:5434/sample_business"
DEFAULT_GROUND_TRUTH = Path("infra/seed/ground_truth.json")

START = dt.date(2025, 1, 1)
END = dt.date(2026, 6, 30)

# --- Reference data ---------------------------------------------------------

REGIONS = [  # (id, name, country)
    (1, "North", "US"),
    (2, "South", "US"),
    (3, "East", "US"),
    (4, "West", "US"),
    (5, "International", "XX"),
]
REGION_IDS = [r[0] for r in REGIONS]
REGION_WEIGHTS = [0.30, 0.20, 0.20, 0.20, 0.10]
WEST_INDEX = 3  # position of West in REGIONS
WEST_REGION_ID = 4
WEST_MONTHLY_GROWTH = 1.03  # West's weight compounds by this every month

CATEGORIES = [(1, "Electronics"), (2, "Home"), (3, "Apparel"), (4, "Books"), (5, "Sports")]
CATEGORY_IDS = [c[0] for c in CATEGORIES]

SUPPLIER_COUNT = 20
PRODUCT_COUNT = 200
CUSTOMER_COUNT = 2000
BASE_ORDERS_PER_DAY = 100

TIERS, TIER_WEIGHTS = ["standard", "premium"], [75, 25]
STATUSES, STATUS_WEIGHTS = ["delivered", "shipped", "pending", "cancelled"], [85, 7, 3, 5]
CHANNELS, CHANNEL_WEIGHTS = ["web", "store", "partner"], [60, 25, 15]
PAYMENT_METHODS = ["card", "paypal", "bank_transfer"]
RETURN_REASONS = ["damaged", "wrong_item", "changed_mind", "defective"]
RETURN_RATE = 0.05

ITEMS_PER_ORDER, ITEMS_WEIGHTS = [1, 2, 3, 4], [50, 30, 15, 5]
QUANTITIES, QUANTITY_WEIGHTS = [1, 2, 3], [70, 20, 10]

# --- Planted patterns (the answer key) --------------------------------------

DIP_MONTH = (2026, 3)
DIP_RATE_MULTIPLIER = 0.5  # March 2026 gets half the usual order rate
LAPSE_CUTOFF = dt.date(2025, 10, 1)  # lapsed customers place no orders after this
LAPSED_SHARE = 0.10

# Load order respects foreign keys: parents before children.
LOAD_ORDER = [
    "regions",
    "categories",
    "suppliers",
    "products",
    "product_suppliers",
    "customers",
    "orders",
    "order_items",
    "payments",
    "returns",
]

COLUMNS = {
    "regions": ("id", "name", "country"),
    "categories": ("id", "name"),
    "suppliers": ("id", "name", "country"),
    "products": ("id", "name", "category_id", "unit_price", "cost", "is_active"),
    "product_suppliers": ("product_id", "supplier_id", "lead_time_days"),
    "customers": ("id", "name", "email", "region_id", "signup_date", "tier"),
    "orders": ("id", "customer_id", "region_id", "order_date", "status", "channel"),
    "order_items": ("id", "order_id", "product_id", "quantity", "unit_price", "discount"),
    "payments": ("id", "order_id", "amount", "method", "paid_at"),
    "returns": ("id", "order_item_id", "quantity", "reason", "returned_at"),
}


@dataclass
class Dataset:
    regions: list[tuple]
    categories: list[tuple]
    suppliers: list[tuple]
    products: list[tuple]
    product_suppliers: list[tuple]
    customers: list[tuple]
    orders: list[tuple]
    order_items: list[tuple]
    payments: list[tuple]
    returns: list[tuple]
    ground_truth: dict

    def tables(self) -> dict[str, list[tuple]]:
        return {name: getattr(self, name) for name in LOAD_ORDER}


def _seasonality(day: dt.date) -> float:
    """Yearly wave between 0.75 and 1.25 so volume isn't flat."""
    return 1.0 + 0.25 * math.sin(2 * math.pi * day.timetuple().tm_yday / 365)


def generate(seed: int = 42) -> Dataset:
    """Build every table in memory. Same seed, same output."""
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)

    suppliers = [
        (sid, fake.company(), rng.choice(["US", "DE", "IN", "CN", "BR"]))
        for sid in range(1, SUPPLIER_COUNT + 1)
    ]
    supplier_ids = [s[0] for s in suppliers]

    products = []
    product_price: dict[int, float] = {}
    product_weight: list[float] = []  # Pareto weights give a few bestsellers
    for pid in range(1, PRODUCT_COUNT + 1):
        category_id = rng.choice(CATEGORY_IDS)
        price = round(rng.uniform(5, 800), 2)
        cost = round(price * rng.uniform(0.45, 0.70), 2)
        is_active = rng.random() > 0.05
        name = f"{fake.word().title()} {fake.word().title()}"
        products.append((pid, name, category_id, price, cost, is_active))
        product_price[pid] = price
        product_weight.append(rng.paretovariate(1.2))
    product_ids = [p[0] for p in products]

    product_suppliers = []
    for pid in product_ids:
        for sid in rng.sample(supplier_ids, rng.choice([1, 2])):
            product_suppliers.append((pid, sid, rng.randint(3, 45)))

    customers = []
    for cid in range(1, CUSTOMER_COUNT + 1):
        # Signup dates all fall before START, so every order has a valid customer.
        signup = dt.date(2023, 1, 1) + dt.timedelta(days=rng.randint(0, 729))
        customers.append(
            (
                cid,
                fake.name(),
                f"customer{cid}@example.com",
                rng.choices(REGION_IDS, REGION_WEIGHTS)[0],
                signup,
                rng.choices(TIERS, TIER_WEIGHTS)[0],
            )
        )
    all_customer_ids = [c[0] for c in customers]
    lapsed = {cid for cid in all_customer_ids if rng.random() < LAPSED_SHARE}
    active_customer_ids = [cid for cid in all_customer_ids if cid not in lapsed]

    orders: list[tuple] = []
    order_items: list[tuple] = []
    payments: list[tuple] = []
    returns: list[tuple] = []
    item_id = payment_id = return_id = order_id = 0

    day = START
    while day <= END:
        month_idx = (day.year - START.year) * 12 + (day.month - START.month)
        west_weight = REGION_WEIGHTS[WEST_INDEX] * WEST_MONTHLY_GROWTH**month_idx
        region_weights = [
            *REGION_WEIGHTS[:WEST_INDEX],
            west_weight,
            *REGION_WEIGHTS[WEST_INDEX + 1 :],
        ]

        rate = BASE_ORDERS_PER_DAY * _seasonality(day)
        if (day.year, day.month) == DIP_MONTH:
            rate *= DIP_RATE_MULTIPLIER
        daily_orders = max(0, round(rng.gauss(rate, math.sqrt(rate))))

        for _ in range(daily_orders):
            order_id += 1
            pool = active_customer_ids if day >= LAPSE_CUTOFF else all_customer_ids
            customer_id = rng.choice(pool)
            region_id = rng.choices(REGION_IDS, region_weights)[0]
            placed_at = dt.datetime.combine(day, dt.time(rng.randint(8, 21), rng.randint(0, 59)))
            status = rng.choices(STATUSES, STATUS_WEIGHTS)[0]
            channel = rng.choices(CHANNELS, CHANNEL_WEIGHTS)[0]
            orders.append((order_id, customer_id, region_id, placed_at, status, channel))

            total = 0.0
            for _ in range(rng.choices(ITEMS_PER_ORDER, ITEMS_WEIGHTS)[0]):
                item_id += 1
                product_id = rng.choices(product_ids, product_weight)[0]
                quantity = rng.choices(QUANTITIES, QUANTITY_WEIGHTS)[0]
                unit_price = product_price[product_id]  # price at time of sale
                discount = 0.10 if rng.random() < 0.10 else 0.0
                order_items.append((item_id, order_id, product_id, quantity, unit_price, discount))
                total += quantity * unit_price * (1 - discount)

                if status == "delivered" and rng.random() < RETURN_RATE:
                    returned_at = placed_at + dt.timedelta(days=rng.randint(5, 20))
                    if returned_at.date() <= END:
                        return_id += 1
                        returns.append(
                            (
                                return_id,
                                item_id,
                                1,
                                rng.choice(RETURN_REASONS),
                                returned_at,
                            )
                        )

            # Cancelled and pending orders are never paid: this is the cancelled-order trap.
            if status in ("delivered", "shipped"):
                payment_id += 1
                payments.append(
                    (
                        payment_id,
                        order_id,
                        round(total, 2),
                        rng.choice(PAYMENT_METHODS),
                        placed_at + dt.timedelta(minutes=rng.randint(1, 30)),
                    )
                )

        day += dt.timedelta(days=1)

    ground_truth = {
        "seed": seed,
        "period": {"start": START.isoformat(), "end": END.isoformat()},
        "revenue_dip": {
            "month": f"{DIP_MONTH[0]}-{DIP_MONTH[1]:02d}",
            "order_rate_multiplier": DIP_RATE_MULTIPLIER,
        },
        "growth_region": {
            "name": "West",
            "region_id": WEST_REGION_ID,
            "monthly_growth": WEST_MONTHLY_GROWTH,
        },
        "lapsed_customers": {
            "count": len(lapsed),
            "last_order_cutoff": LAPSE_CUTOFF.isoformat(),
        },
        "region_ambiguity": (
            "orders.region_id is the sales region. customers.region_id is the "
            "home region and is generated independently of orders."
        ),
        "cancelled_trap": {"status": "cancelled", "has_payment": False},
    }

    return Dataset(
        regions=list(REGIONS),
        categories=list(CATEGORIES),
        suppliers=suppliers,
        products=products,
        product_suppliers=product_suppliers,
        customers=customers,
        orders=orders,
        order_items=order_items,
        payments=payments,
        returns=returns,
        ground_truth=ground_truth,
    )


def load(dsn: str, ds: Dataset) -> None:
    """Replace all sample data. Only run this against the sample database.

    Runs ANALYZE at the end. Without fresh statistics the planner's cost
    estimates are guesses, and the cost ceiling in Policy depends on them.
    """
    rows_by_table = ds.tables()

    with psycopg.connect(dsn) as conn:
        truncate = sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
            sql.SQL(", ").join(sql.Identifier(t) for t in LOAD_ORDER)
        )
        conn.execute(truncate)
        row = conn.execute("SELECT count(*) FROM regions").fetchone()
        if row is None:
            raise RuntimeError("count query returned no rows")
        print(f"rows in regions after truncate: {row[0]}")

    for table in LOAD_ORDER:
        columns = sql.SQL(", ").join(sql.Identifier(c) for c in COLUMNS[table])
        copy_stmt = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table), columns)
        with psycopg.connect(dsn) as conn, conn.cursor() as cur:
            with cur.copy(copy_stmt) as copy:
                for row in rows_by_table[table]:
                    copy.write_row(row)

    with psycopg.connect(dsn) as conn:
        conn.execute("ANALYZE")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate and load the QueryLens sample data.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dsn", default=os.environ.get("QUERYLENS_SAMPLE_DSN", DEFAULT_DSN))
    parser.add_argument("--ground-truth", type=Path, default=DEFAULT_GROUND_TRUTH)
    parser.add_argument(
        "--dry-run", action="store_true", help="generate and print counts; skip the database"
    )
    args = parser.parse_args(argv)

    ds = generate(args.seed)

    args.ground_truth.parent.mkdir(parents=True, exist_ok=True)
    args.ground_truth.write_text(json.dumps(ds.ground_truth, indent=2) + "\n")

    for name, rows in ds.tables().items():
        print(f"{name:>18}: {len(rows):>8,}")

    if args.dry_run:
        return

    load(args.dsn, ds)
    print(f"loaded seed {args.seed} into {args.dsn.rsplit('/', 1)[-1]}")


if __name__ == "__main__":
    main()
