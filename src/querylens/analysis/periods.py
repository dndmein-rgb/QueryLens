"""Resolve named periods against a reference date.

The reference date is passed in, never read from the clock, so the same question
gives the same periods on any day.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal

PeriodKind = Literal["month", "quarter", "year"]


@dataclass(frozen=True)
class Period:
    """A half-open date range [start, end).

    Attributes:
        label: Human-readable name, such as ``2026-03``.
        start: First day included.
        end: First day excluded.
    """

    label: str
    start: dt.date
    end: dt.date

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError("period end must be after start")


def _month_start(d: dt.date) -> dt.date:
    return d.replace(day=1)


def _add_months(d: dt.date, months: int) -> dt.date:
    total = d.year * 12 + (d.month - 1) + months
    return dt.date(total // 12, total % 12 + 1, 1)


def resolve_periods(
    kind: PeriodKind,
    reference: dt.date,
    offset: int = 0,
) -> tuple[Period, Period]:
    """Return (current, previous) periods of the given kind.

    The current period is the one containing ``reference`` shifted back by
    ``offset`` periods. The previous period is the one immediately before it.

    Args:
        kind: ``month``, ``quarter``, or ``year``.
        reference: The reference date, normally the question's "today".
        offset: How many periods back the current period sits. 0 means the
            period containing ``reference``, 1 means the one before it.

    Returns:
        A tuple ``(current, previous)``.

    Raises:
        ValueError: If ``offset`` is negative.
    """
    if offset < 0:
        raise ValueError("offset must not be negative")

    if kind == "month":
        start = _add_months(_month_start(reference), -offset)
        end = _add_months(start, 1)
        prev_start = _add_months(start, -1)
        return (
            Period(start.strftime("%Y-%m"), start, end),
            Period(prev_start.strftime("%Y-%m"), prev_start, start),
        )

    if kind == "quarter":
        quarter_start_month = ((reference.month - 1) // 3) * 3 + 1
        base = dt.date(reference.year, quarter_start_month, 1)
        start = _add_months(base, -3 * offset)
        end = _add_months(start, 3)
        prev_start = _add_months(start, -3)
        return (
            Period(f"{start.year}-Q{(start.month - 1) // 3 + 1}", start, end),
            Period(f"{prev_start.year}-Q{(prev_start.month - 1) // 3 + 1}", prev_start, start),
        )

    year = reference.year - offset
    return (
        Period(str(year), dt.date(year, 1, 1), dt.date(year + 1, 1, 1)),
        Period(str(year - 1), dt.date(year - 1, 1, 1), dt.date(year, 1, 1)),
    )
