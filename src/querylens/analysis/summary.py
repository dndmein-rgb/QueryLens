"""Build the prompt for the summary step and validate the reply against the numbers.

The model receives computed facts only. Its reply is accepted only when every
number it quotes appears in the computed output.
"""

from __future__ import annotations

from decimal import Decimal

from querylens.analysis.grounding import ungrounded_numbers
from querylens.analysis.runner import ComparisonResult

SUMMARY_SYSTEM_PROMPT = """You write a short plain-English summary of a revenue comparison.

Rules:
- Use only the figures in the facts. Do not calculate new numbers.
- Describe causes as hypotheses ("the drop is concentrated in...", "this may reflect...").
- Never claim a cause the facts do not show.
- Two to four sentences. No headings, no bullet points.
"""


class UngroundedSummary(Exception):
    """The summary quoted a figure that the analysis did not compute."""

    def __init__(self, numbers: list[Decimal]) -> None:
        super().__init__(f"summary quotes figures not in the analysis: {numbers}")
        self.numbers = numbers


def build_facts(result: ComparisonResult, top: int = 5) -> str:
    """Render the computed result as the facts block for the model.

    Args:
        result: The computed comparison.
        top: How many segments to include, largest movers first.

    Returns:
        A plain-text block of facts.
    """
    lines = [
        f"Period under analysis: {result.current_label}",
        f"Comparison period: {result.previous_label}",
        f"Total revenue, current: {result.current_total}",
        f"Total revenue, previous: {result.previous_total}",
        f"Total change: {result.total_delta}",
    ]
    if result.pct_change is not None:
        lines.append(f"Total percent change: {result.pct_change}")
    lines.append(f"Breakdown dimension: {result.dimension}")
    for c in result.contributions[:top]:
        lines.append(
            f"- {c.segment}: previous {c.previous}, current {c.current}, "
            f"change {c.delta}, share of total change {c.share_of_change}"
            + (f", percent change {c.pct_change}" if c.pct_change is not None else "")
            + (" (small base)" if c.small_base else "")
        )
    return "\n".join(lines)


def _year_and_month_values(label: str) -> list[Decimal]:
    """Numbers a label contributes: its year, and its month when it has one.

    Works for ``2026``, ``2026-03``, and ``2026-Q2``. Quarters contribute only the year.
    """
    values: list[Decimal] = []
    year = label[:4]
    if year.isdigit():
        values.append(Decimal(year))
    month = label[5:7]
    if month.isdigit():
        values.append(Decimal(month))
    return values


def check_summary(text: str, result: ComparisonResult) -> str:
    """Return the summary if every quoted number is grounded, otherwise raise.

    Args:
        text: The model's summary.
        result: The computed comparison the summary is about.

    Returns:
        The summary text, unchanged.

    Raises:
        UngroundedSummary: If the text quotes a number that was not computed.
    """
    allowed = list(result.numbers)
    allowed += _year_and_month_values(result.current_label)
    allowed += _year_and_month_values(result.previous_label)

    bad = ungrounded_numbers(text, allowed)
    if bad:
        raise UngroundedSummary(bad)
    return text
