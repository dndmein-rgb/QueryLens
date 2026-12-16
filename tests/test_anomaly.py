from decimal import Decimal

import psycopg
import pytest

from querylens.analysis.anomaly import detect_anomalies

D = Decimal


def _series(values: list[str]) -> list[tuple[str, Decimal]]:
    return [(f"m{i}", D(v)) for i, v in enumerate(values)]


def test_flags_a_clear_spike() -> None:
    values = ["100", "102", "98", "101", "99", "100", "500", "100"]
    flagged = detect_anomalies(_series(values))
    assert [a.label for a in flagged] == ["m6"]
    assert flagged[0].robust_z > 0


def test_flags_a_clear_drop_with_negative_sign() -> None:
    values = ["100", "102", "98", "101", "99", "100", "20"]
    flagged = detect_anomalies(_series(values))
    assert flagged and flagged[0].robust_z < 0


def test_steady_series_has_no_anomalies() -> None:
    values = ["100", "101", "99", "100", "102", "98", "100", "101"]
    assert detect_anomalies(_series(values)) == []


def test_points_without_a_full_window_are_never_flagged() -> None:
    values = ["500", "100", "100", "100", "100", "100"]
    assert detect_anomalies(_series(values)) == []


DEFAULT_WINDOW_FOR_TEST = 6


def test_flat_history_flags_any_change() -> None:
    values = ["100", "100", "100", "100", "100", "100", "101"]
    flagged = detect_anomalies(_series(values))
    assert [a.label for a in flagged] == ["m6"]


def test_window_too_small_is_rejected() -> None:
    with pytest.raises(ValueError):
        detect_anomalies(_series(["1", "2"]), window=2)


def test_planted_revenue_dip_is_flagged_on_seed(ro_dsn: str) -> None:
    """Acceptance check: the seeded March 2026 dip appears as an anomaly.

    Uses monthly order counts, the quantity the seed generator shaped directly.
    """
    with psycopg.connect(ro_dsn) as conn:
        rows = conn.execute(
            """
            SELECT to_char(date_trunc('month', order_date), 'YYYY-MM'), COUNT(*)
            FROM orders
            WHERE order_date < '2026-07-01'
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchall()
    series = [(label, D(count)) for label, count in rows]
    labels = [a.label for a in detect_anomalies(series)]
    assert "2026-03" in labels
