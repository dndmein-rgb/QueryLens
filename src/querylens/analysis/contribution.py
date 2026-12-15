"""Rank how much each segment moved a total. Pure arithmetic, no database, no LLM.

Given revenue per (segment, period), the change in the total is the sum of the
per-segment changes. Each segment's share of the change is its delta divided
by the total delta. Ranking by absolute delta puts the biggest movers first.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

#: Segments with a previous value below this are flagged as a small base.
SMALL_BASE_THRESHOLD: Final = Decimal("1000")

PERCENT_PLACES: Final = Decimal("0.1")


@dataclass(frozen=True)
class Contribution:
    """One segment's part in a change.

    Attributes:
        segment: The segment label, such as ``West``.
        previous: Revenue in the comparison period.
        current: Revenue in the period under analysis.
        delta: ``current - previous``.
        share_of_change: Fraction of the total change (may be negative or above 1).
        pct_change: Percentage change against the segment's own previous value,
            or None if the previous value is zero.
        small_base: True when the previous value is below `SMALL_BASE_THRESHOLD`,
            so the percentage swing is unreliable.
    """

    segment: str
    previous: Decimal
    current: Decimal
    delta: Decimal
    share_of_change: Decimal
    pct_change: Decimal | None
    small_base: bool


def rank_contributions(
    rows: list[tuple[str, str, Decimal]],
    current_label: str,
    previous_label: str,
) -> tuple[Decimal, list[Contribution]]:
    """Compute total change and each segment's contribution, largest first.

    Args:
        rows: ``(segment, period_label, revenue)`` tuples. A segment missing in
            one period is treated as zero there.
        current_label: The label of the period under analysis.
        previous_label: The label of the comparison period.

    Returns:
        ``(total_delta, contributions)`` where contributions are sorted by
        absolute delta, largest first, with the segment name as tiebreaker.

    Raises:
        ValueError: If a period label is neither the current nor the previous one.
    """
    by_segment: dict[str, dict[str, Decimal]] = {}
    for segment, period, revenue in rows:
        if period not in (current_label, previous_label):
            raise ValueError(f"unexpected period label {period!r}")
        by_segment.setdefault(segment, {})[period] = Decimal(revenue)

    segments = {
        name: (
            values.get(previous_label, Decimal(0)),
            values.get(current_label, Decimal(0)),
        )
        for name, values in by_segment.items()
    }

    total_delta = sum((cur - prev for prev, cur in segments.values()), Decimal(0))

    contributions: list[Contribution] = []
    for name, (prev, cur) in segments.items():
        delta = cur - prev
        share = Decimal(0) if total_delta == 0 else delta / total_delta
        pct = None if prev == 0 else ((delta / prev) * 100).quantize(PERCENT_PLACES, ROUND_HALF_UP)
        contributions.append(
            Contribution(
                segment=name,
                previous=prev,
                current=cur,
                delta=delta,
                share_of_change=share.quantize(Decimal("0.001"), ROUND_HALF_UP),
                pct_change=pct,
                small_base=prev < SMALL_BASE_THRESHOLD,
            )
        )

    contributions.sort(key=lambda c: (-abs(c.delta), c.segment))
    return total_delta, contributions
