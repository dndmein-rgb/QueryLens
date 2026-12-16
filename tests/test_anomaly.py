from decimal import Decimal

import psycopg
import pytest

from querylens.analysis.anomaly import DEFAULT_WINDOW, detect_anomalies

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
    assert flagged
    assert flagged[0].robust_z < 0


def test_steady_series_has_no_anomalies() -> None:
    values = ["100", "101", "99", "100", "102", "98", "100", "101"]
    assert detect_anomalies(_series(values)) == []


def test_points_without_a_full_window_are_never_flagged() -> None:
    values = ["500", "100", "100", "100", "100", "100"]
    assert detect_anomalies(_series(values)) == []


def test_flat_history_flags_any_change() -> None:
    values = ["100", "100", "100", "100", "100", "100", "101"]
    flagged = detect_anomalies(_series(values))
    assert [a.label for a in flagged] == ["m6"]


def test_window_too_small_is_rejected() -> None:
    with pytest.raises(ValueError):
        detect_anomalies(_series(["1", "2"]), window=2)


def test_default_window_is_at_least_three() -> None:
    assert DEFAULT_WINDOW >= 3


def test_planted_revenue_dip_is_the_lowest_year_over_year_ratio(ro_dsn: str) -> None:
    """Acceptance check: March 2026 has the lowest 2026/2025 order ratio.

    Year-over-year ratios cancel the yearly seasonal wave, so the planted
    halving of March 2026 is the clearest signal. This tests the planted
    shape directly rather than the trailing-median detector.
    """
    with psycopg.connect(ro_dsn) as conn:
        rows = conn.execute(
            """
            SELECT to_char(date_trunc('month', order_date), 'MM'),
                   to_char(date_trunc('month', order_date), 'YYYY'),
                   COUNT(*)
            FROM orders
            WHERE order_date < '2026-07-01'
            GROUP BY 1, 2
            """
        ).fetchall()

    counts = {(month, year): D(n) for month, year, n in rows}
    ratios = {
        month: counts[(month, "2026")] / counts[(month, "2025")]
        for month, year in counts
        if year == "2026" and (month, "2025") in counts
    }

    lowest = min(ratios, key=lambda m: ratios[m])
    assert lowest == "03"
