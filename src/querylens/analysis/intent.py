"""Decide whether a question asks for analysis instead of a single query.

Detection is deterministic keyword matching and is deliberately conservative.
A question that matches nothing goes through the normal SQL pipeline, so a
broad pattern here would hide ordinary questions from the model.

Analysis always measures revenue (see `analysis.templates`). The intent only
selects the period, the breakdown dimension, and whether to compare or scan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from querylens.analysis.periods import PeriodKind

IntentKind = Literal["none", "compare", "anomaly"]

COMPARE_WORDS = re.compile(
    r"\b(why|compare|comparison|versus|vs\.?|drop(?:ped)?|fell|fall|declin\w*|"
    r"increas\w*|grew|grow\w*|change[sd]?)\b",
    re.IGNORECASE,
)
ANOMALY_WORDS = re.compile(
    r"\b(anomal\w*|unusual(?:ly)?|outlier\w*|spikes?|unexpected(?:ly)?)\b",
    re.IGNORECASE,
)
THIS_PERIOD = re.compile(r"\b(this|current) (month|quarter|year)\b", re.IGNORECASE)

PERIOD_NAMES: tuple[tuple[re.Pattern[str], PeriodKind], ...] = (
    (re.compile(r"\bquarter(?:ly)?\b", re.IGNORECASE), "quarter"),
    (re.compile(r"\b(year|yearly|annual)\b", re.IGNORECASE), "year"),
)

DIMENSION_NAMES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bregions?\b", re.IGNORECASE), "region"),
    (re.compile(r"\bcategor(?:y|ies)\b", re.IGNORECASE), "category"),
    (re.compile(r"\b(?:customer )?tiers?\b", re.IGNORECASE), "customer_tier"),
)
DEFAULT_DIMENSION = "region"


@dataclass(frozen=True)
class Intent:
    """What the user asked for, in a form the analysis service can run.

    Attributes:
        kind: ``none`` for ordinary questions, ``compare`` for period comparison,
            ``anomaly`` for a scan of monthly revenue.
        period: The unit of comparison. Ignored by the anomaly scan, which is monthly.
        dimension: The breakdown dimension, a key from `analysis.templates.DIMENSIONS`.
        offset: Periods back from the reference date. 1 means the last complete
            period, which is the default because a partial month cannot be compared fairly.
    """

    kind: IntentKind
    period: PeriodKind = "month"
    dimension: str = DEFAULT_DIMENSION
    offset: int = 1


def _period(text: str) -> PeriodKind:
    for pattern, kind in PERIOD_NAMES:
        if pattern.search(text):
            return kind
    return "month"


def _dimension(text: str) -> str:
    for pattern, name in DIMENSION_NAMES:
        if pattern.search(text):
            return name
    return DEFAULT_DIMENSION


def detect_intent(question: str) -> Intent:
    """Classify a question as analysis or ordinary.

    Anomaly wording takes precedence over comparison wording, because a question
    such as "were there unusual drops?" asks for a scan, not a comparison.

    Args:
        question: The user's message.

    Returns:
        An `Intent` whose kind is ``none`` when the question should go through
        the SQL pipeline.
    """
    text = question.strip()
    if ANOMALY_WORDS.search(text):
        kind: IntentKind = "anomaly"
    elif COMPARE_WORDS.search(text):
        kind = "compare"
    else:
        return Intent(kind="none")

    return Intent(
        kind=kind,
        period=_period(text),
        dimension=_dimension(text),
        offset=0 if THIS_PERIOD.search(text) else 1,
    )
