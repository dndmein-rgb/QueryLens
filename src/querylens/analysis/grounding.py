"""Check that a generated summary uses only numbers the analysis computed.

The LLM writes prose, but every figure in that prose must trace back to the
computed output. This check extracts numbers from the summary and rejects any
that were not supplied.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

# A minus sign counts as a sign only when it is not glued to a word or digit,
# so the hyphen in a date such as 2026-03 is not read as a negative number.
NUMBER_PATTERN = re.compile(r"(?<![\w-])-?\d[\d,]*(?:\.\d+)?")

#: Tolerance for rounding differences when comparing a quoted figure to a computed one.
TOLERANCE = Decimal("0.05")


def extract_numbers(text: str) -> list[Decimal]:
    """Pull every numeric token out of text. Thousands separators are removed.

    Args:
        text: Free text, such as an LLM summary.

    Returns:
        The numbers in order of appearance.
    """
    found: list[Decimal] = []
    for match in NUMBER_PATTERN.finditer(text):
        raw = match.group(0).replace(",", "")
        try:
            found.append(Decimal(raw))
        except InvalidOperation:  # pragma: no cover - the pattern prevents this
            continue
    return found


def ungrounded_numbers(summary: str, allowed: Iterable[Decimal]) -> list[Decimal]:
    """Return numbers in the summary that match no allowed value.

    A quoted figure is grounded when it matches an allowed value, or the
    magnitude of one, within `TOLERANCE`. Percentages and changes are often
    written without their sign, so the magnitude is accepted too. Rounded whole
    numbers are also accepted.

    Args:
        summary: The generated text.
        allowed: Every number the analysis produced.

    Returns:
        The quoted numbers that matched nothing. Empty means the summary is grounded.
    """
    candidates: list[Decimal] = []
    for value in allowed:
        candidates.append(value)
        candidates.append(abs(value))

    bad: list[Decimal] = []
    for quoted in extract_numbers(summary):
        if any(abs(quoted - value) <= TOLERANCE for value in candidates):
            continue
        if any(abs(quoted - round(value)) <= TOLERANCE for value in candidates):
            continue
        bad.append(quoted)
    return bad
