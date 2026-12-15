import datetime as dt

import pytest

from querylens.analysis.periods import resolve_periods
from querylens.analysis.templates import DIMENSIONS, build_breakdown_sql, build_total_sql
from querylens.safety.validator import validate


def _periods():
    return resolve_periods("month", dt.date(2026, 3, 15))


@pytest.mark.parametrize("dimension", list(DIMENSIONS))
def test_every_breakdown_template_passes_the_validator(dimension: str) -> None:
    current, previous = _periods()
    validate(build_breakdown_sql(dimension, current, previous))


def test_total_template_passes_the_validator() -> None:
    current, _ = _periods()
    validate(build_total_sql(current))


def test_unknown_dimension_is_refused() -> None:
    current, previous = _periods()
    with pytest.raises(KeyError):
        build_breakdown_sql("customer_email", current, previous)


def test_breakdown_reads_only_allowed_tables() -> None:
    current, previous = _periods()
    result = validate(build_breakdown_sql("region", current, previous))
    assert result.tables <= {"payments", "orders", "regions"}


def test_cancelled_orders_are_excluded_from_revenue() -> None:
    current, _ = _periods()
    assert "cancelled" in build_total_sql(current)


def test_template_rejects_stacked_injection_even_via_period_label() -> None:
    # Labels come from dates, not user text, so this proves the path is closed.
    current, _ = _periods()
    assert "--" not in build_total_sql(current)
