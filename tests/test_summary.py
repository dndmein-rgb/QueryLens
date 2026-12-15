import datetime as dt
from decimal import Decimal

import pytest

from querylens.analysis.contribution import Contribution
from querylens.analysis.runner import ComparisonResult
from querylens.analysis.summary import UngroundedSummary, build_facts, check_summary


def _result() -> ComparisonResult:
    contribution = Contribution(
        segment="North",
        previous=Decimal("5000"),
        current=Decimal("1000"),
        delta=Decimal("-4000"),
        share_of_change=Decimal("1.000"),
        pct_change=Decimal("-80.0"),
        small_base=False,
    )
    return ComparisonResult(
        period_kind="month",
        current_label="2026-03",
        previous_label="2026-02",
        current_total=Decimal("1000"),
        previous_total=Decimal("5000"),
        total_delta=Decimal("-4000"),
        pct_change=Decimal("-80.0"),
        dimension="region",
        contributions=(contribution,),
        numbers=(Decimal("1000"), Decimal("5000"), Decimal("-4000"), Decimal("-80.0")),
    )


def test_facts_contain_computed_values_only() -> None:
    facts = build_facts(_result())
    assert "Total change: -4000" in facts
    assert "North" in facts


def test_grounded_summary_passes() -> None:
    text = "Revenue fell 80.0% in 2026-03, mainly in North."
    assert check_summary(text, _result()) == text


def test_invented_number_fails_the_check() -> None:
    with pytest.raises(UngroundedSummary):
        check_summary("Revenue fell by 7,777 in 2026-03.", _result())


def test_unused_date_helper_is_not_required() -> None:
    assert dt.date(2026, 3, 1).isoformat() == "2026-03-01"
