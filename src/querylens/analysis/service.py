"""Run analysis questions end to end: compute, describe, and check the description.

Analysis is anchored to the data, not the wall clock. "Last month" means the
last complete month that has orders, so a sample database whose data ends in
June answers about June, even when the clock says December.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from querylens.analysis.anomaly import (
    MIN_YOY_POINTS,
    Anomaly,
    detect_yoy_anomalies,
    yoy_ratios,
)
from querylens.analysis.intent import Intent
from querylens.analysis.periods import resolve_periods
from querylens.analysis.runner import ComparisonResult, compare_periods
from querylens.analysis.summary import (
    SUMMARY_SYSTEM_PROMPT,
    UngroundedSummary,
    build_facts,
    check_summary,
)
from querylens.analysis.templates import (
    build_breakdown_sql,
    build_last_order_sql,
    build_monthly_revenue_sql,
)
from querylens.config import Settings
from querylens.llm import LLM
from querylens.pipeline.explain import JoinCheck, build_explanation
from querylens.safety.executor import run_query
from querylens.safety.validator import validate
from querylens.schema.models import Schema

logger = logging.getLogger(__name__)

#: The model gets this many tries to write a grounded summary before the
#: deterministic fallback is used.
MAX_SUMMARY_ATTEMPTS = 2

MONEY_PLACES = Decimal("0.01")
PERCENT_PLACES = Decimal("0.1")
Z_PLACES = Decimal("0.01")

#: How the summary text was produced. The UI shows this, so users know whether
#: the wording came from the model, was checked, or is the deterministic fallback.
SummarySource = Literal[
    "model",
    "deterministic",
    "fallback_unverified",
    "fallback_provider",
    "fallback_empty",
]

COMPARISON_COLUMNS = (
    "segment",
    "previous",
    "current",
    "change",
    "share_of_change",
    "pct_change",
)
ANOMALY_COLUMNS = ("month", "revenue_vs_last_year_pct", "typical_pct", "robust_z")

REVENUE_ASSUMPTION = "Revenue is payments on orders that are not cancelled, dated by order date."


@dataclass(frozen=True)
class Summary:
    """Summary text and how it was produced.

    Attributes:
        text: The text to show the user.
        source: Where the text came from. See `SummarySource`.
    """

    text: str
    source: SummarySource


@dataclass(frozen=True)
class AnalysisReport:
    """The output of one analysis question, ready for the API.

    Attributes:
        kind: ``compare`` or ``anomaly``.
        summary: Plain-English description of the result.
        summary_source: How the summary was produced.
        columns: Column names of the result table.
        rows: Result table rows, already rounded for display.
        sql: The SQL that produced the table. It is safe to re-run and to use as a follow-up base.
        tables: Base tables the SQL reads.
        joins: Join checks for the SQL, using the same explainer as the SQL path.
        assumptions: Interpretations the user should know about.
        totals: Headline figures for comparisons, or None.
        anomalies: Flagged months for scans, or empty.
    """

    kind: str
    summary: str
    summary_source: SummarySource
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    sql: str
    tables: tuple[str, ...]
    joins: tuple[JoinCheck, ...]
    assumptions: tuple[str, ...] = ()
    totals: dict[str, Any] | None = None
    anomalies: tuple[dict[str, Any], ...] = ()

    @property
    def grounded(self) -> bool:
        """True when every figure in the summary is known to be computed."""
        return self.summary_source in ("model", "deterministic")


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_PLACES, ROUND_HALF_UP)


def _percent(ratio: Decimal) -> Decimal:
    return (ratio * 100).quantize(PERCENT_PLACES, ROUND_HALF_UP)


def _z(value: Decimal) -> Decimal | None:
    """Round a z-score for display. Infinite values have no finite display form."""
    return value.quantize(Z_PLACES, ROUND_HALF_UP) if value.is_finite() else None


def coverage_note(data_end: dt.date | None) -> str:
    """One sentence saying how far the data goes."""
    if data_end is None:
        return "No order data was found."
    return f"Order data runs through {data_end.isoformat()}."


def anchor_for(today: dt.date, data_end: dt.date | None) -> dt.date:
    """The date that "last month" and similar phrases are measured from.

    The day after the last order is used, so the month containing the last
    order counts as complete. Without order data, the real date is used.

    Args:
        today: The real reference date.
        data_end: The date of the latest order, or None if there are none.

    Returns:
        The earlier of today and the day after the last order.
    """
    if data_end is None:
        return today
    return min(today, data_end + dt.timedelta(days=1))


def fetch_data_end(dsn: str, settings: Settings) -> dt.date | None:
    """Date of the most recent order, or None if the table is empty."""
    result = run_query(dsn, validate(build_last_order_sql(), settings.policy), settings.policy)
    value = result.rows[0][0] if result.rows else None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return None


def fallback_summary(result: ComparisonResult, note: str) -> str:
    """Describe a comparison without an LLM. Every figure comes from the result."""
    if result.current_total == 0 and result.previous_total == 0:
        return (
            f"No revenue was recorded in {result.previous_label} or {result.current_label}. {note}"
        )
    top = result.contributions[0]
    pct = "n/a" if result.pct_change is None else f"{_percent(result.pct_change / 100)}%"
    return (
        f"Total revenue went from {_money(result.previous_total)} in {result.previous_label} "
        f"to {_money(result.current_total)} in {result.current_label} ({pct}). "
        f"The largest change came from {top.segment} ({_money(top.delta):+}), "
        f"which accounts for {top.share_of_change} of the total change. "
        "These figures show where the change happened, not why it happened. "
        f"{note}"
    )


def summarize(llm: LLM, result: ComparisonResult, note: str) -> Summary:
    """Ask the model for a summary and accept it only if its figures are grounded.

    An empty comparison never calls the model. A provider failure is not an
    error for the user, because the computed figures are still correct.

    Args:
        llm: The model interface.
        result: The computed comparison.
        note: The coverage sentence to include in deterministic text.

    Returns:
        The summary text and its source.
    """
    if result.current_total == 0 and result.previous_total == 0:
        return Summary(fallback_summary(result, note), "fallback_empty")

    facts = build_facts(result)
    prompt = facts
    provider_failed = False
    for _ in range(MAX_SUMMARY_ATTEMPTS):
        try:
            reply = llm.complete(SUMMARY_SYSTEM_PROMPT, prompt)
        except Exception as exc:
            logger.warning("summary model call failed: %s: %s", type(exc).__name__, exc)
            provider_failed = True
            break
        try:
            return Summary(check_summary(reply.text.strip(), result), "model")
        except UngroundedSummary:
            prompt = (
                facts + "\n\nYour previous summary quoted a figure that is not in the facts. "
                "Use only the figures listed above."
            )

    source: SummarySource = "fallback_provider" if provider_failed else "fallback_unverified"
    return Summary(fallback_summary(result, note), source)


def run_comparison(
    intent: Intent,
    dsn: str,
    settings: Settings,
    llm: LLM,
    anchor: dt.date,
    data_end: dt.date | None,
    schema: Schema | None,
) -> AnalysisReport:
    """Compare two periods, measured from the data anchor, and describe the result."""
    result = compare_periods(dsn, settings, intent.period, intent.dimension, anchor, intent.offset)
    current, previous = resolve_periods(intent.period, anchor, intent.offset)
    note = coverage_note(data_end)
    summary = summarize(llm, result, note)

    sql = build_breakdown_sql(intent.dimension, current, previous)
    validated = validate(sql, settings.policy)
    assumptions = (
        REVENUE_ASSUMPTION,
        note,
        f"Comparing {result.current_label} with {result.previous_label}.",
    )
    explanation = build_explanation(validated.tables, validated.joins, assumptions, schema)

    rows = tuple(
        (
            c.segment,
            _money(c.previous),
            _money(c.current),
            _money(c.delta),
            c.share_of_change,
            c.pct_change,
        )
        for c in result.contributions
    )
    totals: dict[str, Any] = {
        "period": result.current_label,
        "previous_period": result.previous_label,
        "current_total": _money(result.current_total),
        "previous_total": _money(result.previous_total),
        "total_change": _money(result.total_delta),
        "pct_change": result.pct_change,
        "dimension": result.dimension,
    }
    return AnalysisReport(
        kind="compare",
        summary=summary.text,
        summary_source=summary.source,
        columns=COMPARISON_COLUMNS,
        rows=rows,
        sql=sql,
        tables=explanation.tables,
        joins=explanation.joins,
        assumptions=explanation.assumptions,
        totals=totals,
    )


def monthly_series(dsn: str, settings: Settings, anchor: dt.date) -> list[tuple[str, Decimal]]:
    """Full-month revenue as ``(YYYY-MM, revenue)`` pairs in time order, up to the anchor."""
    result = run_query(
        dsn,
        validate(build_monthly_revenue_sql(anchor), settings.policy),
        settings.policy,
    )
    series: list[tuple[str, Decimal]] = []
    for month, revenue in result.rows:
        label = month.strftime("%Y-%m") if isinstance(month, dt.datetime | dt.date) else str(month)
        series.append((label, Decimal(str(revenue))))
    return series


def describe_anomalies(flagged: list[Anomaly], checked: int) -> str:
    """Describe a year-over-year scan in plain text. Every figure is a computed value.

    Args:
        flagged: Anomalies from `detect_yoy_anomalies`.
        checked: How many months had a same-month comparison last year.

    Returns:
        The description.
    """
    if checked < MIN_YOY_POINTS:
        return (
            "Not enough months have a same-month comparison from last year to scan. "
            f"At least {MIN_YOY_POINTS} are needed."
        )
    if not flagged:
        return (
            f"Compared {checked} months with the same month last year. "
            "None stood out from the others."
        )
    lines = [
        f"{a.label}: revenue was {_percent(a.value)}% of the same month last year, "
        f"against a typical {_percent(a.baseline)}% (robust z {a.robust_z:.1f})."
        for a in flagged
    ]
    return (
        " ".join(lines)
        + " These are statistical outliers. They show where to look, not confirmed causes."
    )


def run_anomaly(
    dsn: str,
    settings: Settings,
    anchor: dt.date,
    data_end: dt.date | None,
    schema: Schema | None,
) -> AnalysisReport:
    """Scan monthly revenue for months that differ from the same month last year."""
    series = monthly_series(dsn, settings, anchor)
    ratios = yoy_ratios(series)
    flagged = detect_yoy_anomalies(series)
    sql = build_monthly_revenue_sql(anchor)
    validated = validate(sql, settings.policy)

    rows = tuple(
        (a.label, _percent(a.value), _percent(a.baseline), _z(a.robust_z)) for a in flagged
    )
    anomalies = tuple(
        {
            "label": a.label,
            "revenue_vs_last_year_pct": _percent(a.value),
            "typical_pct": _percent(a.baseline),
            "robust_z": _z(a.robust_z),
        }
        for a in flagged
    )
    assumptions = (
        REVENUE_ASSUMPTION,
        coverage_note(data_end),
        "Each month is compared with the same month of the prior year. "
        "Months without a prior-year match are not scanned.",
    )
    explanation = build_explanation(validated.tables, validated.joins, assumptions, schema)
    return AnalysisReport(
        kind="anomaly",
        summary=describe_anomalies(flagged, len(ratios)),
        summary_source="deterministic",
        columns=ANOMALY_COLUMNS,
        rows=rows,
        sql=sql,
        tables=explanation.tables,
        joins=explanation.joins,
        assumptions=explanation.assumptions,
        anomalies=anomalies,
    )


def run_analysis(
    intent: Intent,
    dsn: str,
    settings: Settings,
    llm: LLM,
    today: dt.date,
    schema: Schema | None = None,
) -> AnalysisReport:
    """Dispatch an analysis intent to its runner, anchored to the data.

    Args:
        intent: A ``compare`` or ``anomaly`` intent.
        dsn: Read-only connection string.
        settings: Supplies the policy.
        llm: Used only for comparison wording.
        today: The real reference date. Capped by the data's last order.
        schema: Structured schema, for join checks. Joins are uncertain without it.

    Returns:
        The analysis report.

    Raises:
        ValueError: If the intent is ``none``.
    """
    if intent.kind not in ("compare", "anomaly"):
        raise ValueError("intent does not request analysis")

    data_end = fetch_data_end(dsn, settings)
    anchor = anchor_for(today, data_end)
    if intent.kind == "compare":
        return run_comparison(intent, dsn, settings, llm, anchor, data_end, schema)
    return run_anomaly(dsn, settings, anchor, data_end, schema)
