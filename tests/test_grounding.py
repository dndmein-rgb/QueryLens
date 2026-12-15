from decimal import Decimal

from querylens.analysis.grounding import extract_numbers, ungrounded_numbers


def test_extract_handles_separators_and_decimals() -> None:
    assert extract_numbers("Revenue fell 1,250.5 to 900") == [
        Decimal("1250.5"),
        Decimal("900"),
    ]


def test_grounded_summary_has_no_bad_numbers() -> None:
    allowed = [Decimal("4000"), Decimal("12.5")]
    assert ungrounded_numbers("Revenue fell by 4,000 (12.5%).", allowed) == []


def test_invented_figure_is_caught() -> None:
    allowed = [Decimal("4000")]
    assert ungrounded_numbers("Revenue fell by 9,999.", allowed) == [Decimal("9999")]


def test_rounding_within_tolerance_is_accepted() -> None:
    allowed = [Decimal("4000.04")]
    assert ungrounded_numbers("About 4000.", allowed) == []
