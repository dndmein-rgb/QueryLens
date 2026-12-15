import datetime as dt

import pytest

from querylens.analysis.periods import resolve_periods


def test_month_current_and_previous() -> None:
    current, previous = resolve_periods("month", dt.date(2026, 3, 15))
    assert current.label == "2026-03"
    assert current.start == dt.date(2026, 3, 1)
    assert current.end == dt.date(2026, 4, 1)
    assert previous.label == "2026-02"


def test_month_crosses_year_boundary() -> None:
    _, previous = resolve_periods("month", dt.date(2026, 1, 10))
    assert previous.label == "2025-12"
    assert previous.end == dt.date(2026, 1, 1)


def test_month_offset_goes_back() -> None:
    current, _ = resolve_periods("month", dt.date(2026, 3, 15), offset=1)
    assert current.label == "2026-02"


def test_quarter_label_and_bounds() -> None:
    current, previous = resolve_periods("quarter", dt.date(2026, 5, 2))
    assert current.label == "2026-Q2"
    assert current.start == dt.date(2026, 4, 1)
    assert previous.label == "2026-Q1"


def test_quarter_crosses_year() -> None:
    _, previous = resolve_periods("quarter", dt.date(2026, 2, 1))
    assert previous.label == "2025-Q4"


def test_year_periods() -> None:
    current, previous = resolve_periods("year", dt.date(2026, 7, 1))
    assert current.label == "2026"
    assert previous.label == "2025"
    assert previous.end == dt.date(2026, 1, 1)


def test_negative_offset_is_rejected() -> None:
    with pytest.raises(ValueError):
        resolve_periods("month", dt.date(2026, 3, 1), offset=-1)
