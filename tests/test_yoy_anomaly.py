from decimal import Decimal

from querylens.analysis.anomaly import detect_yoy_anomalies, flag_outliers, yoy_ratios

D = Decimal


def test_yoy_ratio_pairs_each_month_with_the_same_month_last_year() -> None:
    series = [("2025-03", D("100")), ("2026-03", D("150")), ("2026-04", D("120"))]
    ratios = dict(yoy_ratios(series))
    assert ratios == {"2026-03": D("1.5")}


def test_months_without_a_prior_year_match_are_skipped() -> None:
    series = [("2026-01", D("100")), ("2026-02", D("100"))]
    assert yoy_ratios(series) == []


def test_yoy_detector_flags_a_single_low_month_among_steady_growth() -> None:
    # Every month grows about 30% on last year, except one that drops to 40%.
    series = [
        ("2025-01", D("100")),
        ("2025-02", D("100")),
        ("2025-03", D("100")),
        ("2025-04", D("100")),
        ("2025-05", D("100")),
        ("2025-06", D("100")),
        ("2026-01", D("130")),
        ("2026-02", D("131")),
        ("2026-03", D("40")),
        ("2026-04", D("129")),
        ("2026-05", D("130")),
        ("2026-06", D("132")),
    ]
    flagged = detect_yoy_anomalies(series)
    assert [a.label for a in flagged] == ["2026-03"]
    assert flagged[0].robust_z < 0


def test_growth_alone_is_not_flagged_by_the_yoy_detector() -> None:
    series = [
        ("2025-01", D("100")),
        ("2025-02", D("100")),
        ("2025-03", D("100")),
        ("2025-04", D("100")),
        ("2026-01", D("150")),
        ("2026-02", D("150")),
        ("2026-03", D("150")),
        ("2026-04", D("150")),
    ]
    assert detect_yoy_anomalies(series) == []


def test_too_few_points_returns_nothing() -> None:
    assert flag_outliers([("a", D("1")), ("b", D("9"))]) == []
