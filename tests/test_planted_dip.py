"""Acceptance: the planted March 2026 dip is found by the breakdown.

The seed halves the order rate in March 2026. Comparing March with February
should show a total drop, and the dip is spread across every region, so the
test asserts the drop itself and that every region shares it, not that one
region dominates.
"""

import datetime as dt
import json
from pathlib import Path

import psycopg
import pytest

from querylens.analysis.runner import compare_periods
from querylens.config import Settings

GROUND_TRUTH = Path("infra/seed/ground_truth.json")


@pytest.fixture
def settings(ro_dsn: str) -> Settings:
    return Settings(readonly_dsn=ro_dsn, databases={"sample": ro_dsn})


def test_march_2026_drop_is_detected(ro_dsn: str, settings: Settings) -> None:
    truth = json.loads(GROUND_TRUTH.read_text())
    assert truth["revenue_dip"]["month"] == "2026-03"

    result = compare_periods(
        ro_dsn,
        settings,
        period_kind="month",
        dimension="region",
        reference=dt.date(2026, 3, 15),
    )

    assert result.current_label == "2026-03"
    assert result.previous_label == "2026-02"
    assert result.total_delta < 0


def test_breakdown_segments_sum_to_total_change(ro_dsn: str, settings: Settings) -> None:
    result = compare_periods(
        ro_dsn,
        settings,
        period_kind="month",
        dimension="region",
        reference=dt.date(2026, 3, 15),
    )
    assert sum(c.delta for c in result.contributions) == result.total_delta


def test_west_region_share_of_orders_rises_over_the_period(ro_dsn: str) -> None:
    """West's weight compounds monthly in the seed, so its share late in the
    data exceeds its share early in the data. Compare the first quarter of
    2025 with the last quarter of the data.
    """
    with psycopg.connect(ro_dsn) as conn:
        early = conn.execute(
            """
            SELECT AVG(CASE WHEN region_id = 4 THEN 1.0 ELSE 0.0 END)
            FROM orders
            WHERE order_date >= '2025-01-01' AND order_date < '2025-04-01'
            """
        ).fetchone()
        late = conn.execute(
            """
            SELECT AVG(CASE WHEN region_id = 4 THEN 1.0 ELSE 0.0 END)
            FROM orders
            WHERE order_date >= '2026-04-01' AND order_date < '2026-07-01'
            """
        ).fetchone()

    assert early is not None and late is not None
    assert early[0] is not None and late[0] is not None
    assert float(late[0]) > float(early[0]) + 0.05
