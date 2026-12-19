"""Run a period comparison end to end: resolve periods, query, rank.

This module returns data only. Wording is the summary step's job, and it is
checked by `grounding.ungrounded_numbers` before anything reaches the user.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from querylens.analysis.contribution import Contribution, rank_contributions
from querylens.analysis.periods import PeriodKind, resolve_periods
from querylens.analysis.templates import DIMENSIONS, build_breakdown_sql, build_total_sql
from querylens.config import Settings
from querylens.safety.executor import run_query
from querylens.safety.pools import PoolRegistry
from querylens.safety.validator import validate

Metric = Literal["revenue"]


@dataclass(frozen=True)
class ComparisonResult:
    """Computed output for one "why did X change" question.

    Attributes:
        period_kind: ``month``, ``quarter``, or ``year``.
        current_label: The period under analysis.
        previous_label: The comparison period.
        current_total: Total revenue in the current period.
        previous_total: Total revenue in the comparison period.
        total_delta: Change in total revenue.
        pct_change: Percentage change of the total, or None when the base is zero.
        dimension: The dimension the breakdown used.
        contributions: Segments ranked by their size of change.
        numbers: Every figure the summary may quote, for grounding.
    """

    period_kind: PeriodKind
    current_label: str
    previous_label: str
    current_total: Decimal
    previous_total: Decimal
    total_delta: Decimal
    pct_change: Decimal | None
    dimension: str
    contributions: tuple[Contribution, ...]
    numbers: tuple[Decimal, ...] = ()


def _pct(delta: Decimal, base: Decimal) -> Decimal | None:
    if base == 0:
        return None
    return (delta / base * 100).quantize(Decimal("0.1"))


def compare_periods(
    dsn: str,
    settings: Settings,
    period_kind: PeriodKind,
    dimension: str,
    reference: dt.date,
    offset: int = 0,
    registry: PoolRegistry | None = None,
) -> ComparisonResult:
    """Compare the current period with the previous one, broken down by a dimension.

    Args:
        dsn: Read-only connection string.
        settings: Supplies the policy used by the validator and executor.
        period_kind: The unit of comparison.
        dimension: A key from `DIMENSIONS`.
        reference: The reference date, normally the question's "today".
        offset: Periods back from the reference.
        registry: Pool registry for execution. Direct connections when None.

    Returns:
        A `ComparisonResult`.

    Raises:
        KeyError: If ``dimension`` is not on the allowlist.
        ExecutionError: Propagated unchanged from the executor.
        ValidationError: Propagated unchanged from the validator.
    """
    if dimension not in DIMENSIONS:
        raise KeyError(f"dimension {dimension!r} is not allowed")

    current, previous = resolve_periods(period_kind, reference, offset)

    total_now = run_query(
        dsn,
        validate(build_total_sql(current), settings.policy),
        settings.policy,
        registry=registry,
    )
    total_before = run_query(
        dsn,
        validate(build_total_sql(previous), settings.policy),
        settings.policy,
        registry=registry,
    )
    current_total = Decimal(str(total_now.rows[0][0]))
    previous_total = Decimal(str(total_before.rows[0][0]))

    breakdown = run_query(
        dsn,
        validate(build_breakdown_sql(dimension, current, previous), settings.policy),
        settings.policy,
        registry=registry,
    )
    rows = [(str(seg), str(per), Decimal(str(rev))) for seg, per, rev in breakdown.rows]
    total_delta, contributions = rank_contributions(rows, current.label, previous.label)

    pct_total = _pct(current_total - previous_total, previous_total)
    numbers = _numbers_for(current_total, previous_total, total_delta, pct_total, contributions)

    return ComparisonResult(
        period_kind=period_kind,
        current_label=current.label,
        previous_label=previous.label,
        current_total=current_total,
        previous_total=previous_total,
        total_delta=total_delta,
        pct_change=pct_total,
        dimension=dimension,
        contributions=tuple(contributions),
        numbers=numbers,
    )


def _numbers_for(
    current_total: Decimal,
    previous_total: Decimal,
    total_delta: Decimal,
    pct_total: Decimal | None,
    contributions: list[Contribution],
) -> tuple[Decimal, ...]:
    """Every figure a summary is allowed to quote."""
    values: list[Decimal] = [current_total, previous_total, total_delta]
    if pct_total is not None:
        values.append(pct_total)
    for c in contributions:
        values.extend([c.previous, c.current, c.delta, c.share_of_change])
        if c.pct_change is not None:
            values.append(c.pct_change)
    return tuple(values)
