"""Fixed SQL shapes for period totals and per-dimension breakdowns.

Templates are the only place analysis SQL is written. The LLM never writes
these queries, and it never supplies raw identifiers. It names a dimension from
the allowlist below, and the template maps that name to a fixed column.

Every template returns SQL text. That text still goes through the validator and
executor, so the safety layer is not bypassed.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from querylens.analysis.periods import Period


@dataclass(frozen=True)
class Dimension:
    """A segment the breakdown may group by.

    Attributes:
        name: The public name the model and users see.
        join_sql: The FROM/JOIN fragment that brings the column into scope.
        column_sql: The SQL expression that yields the segment label.
    """

    name: str
    join_sql: str
    column_sql: str


#: The only dimensions a breakdown may use. Adding one is a code review event,
#: because each entry is raw SQL that will run.
DIMENSIONS: dict[str, Dimension] = {
    "region": Dimension(
        name="region",
        join_sql="JOIN regions d ON d.id = o.region_id",
        column_sql="d.name",
    ),
    "category": Dimension(
        name="category",
        join_sql=(
            "JOIN order_items oi_d ON oi_d.order_id = o.id "
            "JOIN products pr_d ON pr_d.id = oi_d.product_id "
            "JOIN categories d ON d.id = pr_d.category_id"
        ),
        column_sql="d.name",
    ),
    "customer_tier": Dimension(
        name="customer_tier",
        join_sql="JOIN customers d ON d.id = o.customer_id",
        column_sql="d.tier",
    ),
}

#: Revenue is the sum of payments on orders that are not cancelled, matching
#: the gold set's definition. Payments are attributed to the order's date.
REVENUE_FROM = "FROM payments p JOIN orders o ON o.id = p.order_id AND o.status <> 'cancelled'"


def _window(period: Period) -> str:
    return (
        f"o.order_date >= '{period.start.isoformat()}' "
        f"AND o.order_date < '{period.end.isoformat()}'"
    )


def build_total_sql(period: Period) -> str:
    """Total revenue for one period. Dates are ISO literals built from `Period`."""
    return f"SELECT COALESCE(SUM(p.amount), 0) AS total {REVENUE_FROM} WHERE {_window(period)}"


def build_breakdown_sql(dimension: str, current: Period, previous: Period) -> str:
    """Revenue by segment for two periods, one row per (segment, period).

    Args:
        dimension: A key from `DIMENSIONS`.
        current: The period under analysis.
        previous: The comparison period.

    Returns:
        A SQL statement returning ``segment``, ``period``, and ``revenue``.

    Raises:
        KeyError: If ``dimension`` is not on the allowlist.
    """
    dim = DIMENSIONS[dimension]
    return (
        f"SELECT {dim.column_sql} AS segment, "
        "CASE WHEN o.order_date >= "
        f"'{current.start.isoformat()}' AND o.order_date < '{current.end.isoformat()}' "
        f"THEN '{current.label}' ELSE '{previous.label}' END AS period, "
        "COALESCE(SUM(p.amount), 0) AS revenue "
        f"{REVENUE_FROM} {dim.join_sql} "
        f"WHERE ({_window(current)}) OR ({_window(previous)}) "
        f"GROUP BY 1, 2"
    )


def iso_range(start: dt.date, end: dt.date) -> str:
    """Helper for tests and docs: a readable half-open range."""
    return f"[{start.isoformat()}, {end.isoformat()})"
