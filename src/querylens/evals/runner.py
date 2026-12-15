"""Run the gold set through the pipeline, score each case, and save a report."""

from __future__ import annotations

import json
import statistics
import subprocess
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from querylens.app import make_graph
from querylens.config import Settings
from querylens.evals.compare import results_match
from querylens.evals.gold import GoldCase
from querylens.llm import LLM
from querylens.pipeline.graph import PipelineGraph, answer
from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import run_query
from querylens.safety.validator import validate

#: Fixed reference date. Relative questions like "last month" resolve against this,
#: so a report from today compares fairly with one from next month.
REFERENCE_DATE = date(2026, 7, 1)

RUNS_DIR = Path("evals/runs")


class GoldSetError(Exception):
    """A reference query is broken. That is a gold-set bug, not a model failure."""


@dataclass(frozen=True)
class CaseOutcome:
    """The score for one case.

    Attributes:
        case_id: The gold case id.
        category: The gold case category.
        status: ``correct``, ``wrong_result``, ``error``, ``missed_clarification``,
            or ``false_clarification``.
        error_category: The pipeline's final error category, or None.
        predicted_sql: The SQL the model produced, or None.
        latency_ms: End-to-end time for the question.
        tokens: Generation tokens used across all attempts.
        attempts: Number of generation attempts made.
        first_failure: Category of the first failed attempt, or None if
            the first attempt succeeded.
        expects: What the case expected, ``sql`` or ``clarify``.
        clarified: True if the pipeline asked a clarifying question.
        wants_chart: True if the gold case expects a chart.
        chart_drawn: True if a validated chart payload was returned.
        chart_skipped: The reason a chart was rejected, or None.
    """

    case_id: str
    category: str
    status: str
    error_category: str | None
    predicted_sql: str | None
    latency_ms: float
    tokens: int
    attempts: int
    first_failure: str | None
    expects: str = "sql"
    clarified: bool = False
    wants_chart: bool = False
    chart_drawn: bool = False
    chart_skipped: str | None = None


def _run_case(graph: PipelineGraph, settings: Settings, case: GoldCase) -> CaseOutcome:
    """Score one case: SQL correctness for sql cases, clarification for clarify cases.

    Args:
        graph: The compiled pipeline.
        settings: Supplies the DSN and policy.
        case: The case to score.

    Returns:
        The outcome for this case.
    """
    try:
        reference = validate(case.reference_sql, settings.policy)
        expected = run_query(settings.readonly_dsn, reference, settings.policy)
    except (ValidationError, ExecutionError) as exc:
        raise GoldSetError(f"case {case.id}: reference SQL failed: {exc}") from exc

    result = answer(graph, case.question, REFERENCE_DATE)
    clarified = result.clarification_question is not None
    first_failure = result.attempt_log[0].error_category if result.attempt_log else None

    if case.expects == "clarify":
        status = "correct" if clarified else "missed_clarification"
    elif clarified:
        status = "false_clarification"
    elif result.error is not None:
        status = "error"
    elif results_match(expected.rows, result.rows, ordered=case.ordered):
        status = "correct"
    else:
        status = "wrong_result"

    return CaseOutcome(
        case_id=case.id,
        category=case.category,
        status=status,
        error_category=result.error_category,
        predicted_sql=result.sql,
        latency_ms=result.latency_ms,
        tokens=result.tokens,
        attempts=result.attempts,
        first_failure=first_failure,
        expects=case.expects,
        clarified=clarified,
        wants_chart=case.wants_chart,
        chart_drawn=result.chart is not None,
        chart_skipped=result.chart_skipped,
    )


def chart_outcomes(outcomes: list[CaseOutcome]) -> dict[str, int]:
    """Count chart results. A chart that is neither drawn nor explained is a failure.

    Args:
        outcomes: One outcome per case.

    Returns:
        ``drawn``, ``rejected_with_reason``, ``unexplained``, and ``failures``.
        ``failures`` counts cases that wanted a chart and got neither a drawn
        chart nor a reason.
    """
    counts = {"drawn": 0, "rejected_with_reason": 0, "unexplained": 0, "failures": 0}
    for o in outcomes:
        if o.chart_drawn:
            counts["drawn"] += 1
        elif o.chart_skipped:
            counts["rejected_with_reason"] += 1
        elif o.wants_chart:
            counts["unexplained"] += 1
            counts["failures"] += 1
    return counts


def clarification_precision(outcomes: list[CaseOutcome]) -> float | None:
    """Of the questions the model asked about, how many needed asking?

    Args:
        outcomes: One outcome per case.

    Returns:
        A ratio from 0 to 1, or None if there were no clarifications.
    """
    asked = [o for o in outcomes if o.clarified]
    if not asked:
        return None
    needed = sum(o.expects == "clarify" for o in asked)
    return round(needed / len(asked), 3)


def clarification_recall(outcomes: list[CaseOutcome]) -> float | None:
    """Of the questions that needed asking, how many did the model ask?

    Args:
        outcomes: One outcome per case.

    Returns:
        A ratio from 0 to 1, or None if no case needed a question.
    """
    needed = [o for o in outcomes if o.expects == "clarify"]
    if not needed:
        return None
    return round(sum(o.clarified for o in needed) / len(needed), 3)


def run_eval(
    settings: Settings,
    llm: LLM,
    cases: list[GoldCase],
    runs_dir: Path = RUNS_DIR,
) -> dict[str, Any]:
    """Score every case and save the report to disk.

    Args:
        settings: Supplies the DSN, policy, and sample allowlist.
        llm: The model interface.
        cases: The gold cases to run.
        runs_dir: Where the JSON report is written.

    Returns:
        The summary report, as also written to `runs_dir`.

    Raises:
        GoldSetError: If a reference query fails validation or execution.
    """
    graph = make_graph(
        dsn=settings.readonly_dsn,
        llm=llm,
        policy=settings.policy,
        sample_allowlist=settings.sample_allowlist,
    )
    outcomes: list[CaseOutcome] = []
    for index, case in enumerate(cases):
        if index > 0 and settings.eval_delay_s > 0:
            time.sleep(settings.eval_delay_s)  # stay under free-tier rate limits
        outcomes.append(_run_case(graph, settings, case))
    report = summarize(outcomes, git_rev=current_git_rev())
    save_report(report, runs_dir)
    return report


def summarize(outcomes: list[CaseOutcome], git_rev: str) -> dict[str, Any]:
    """Compute the headline metrics from per-case outcomes.

    Args:
        outcomes: One outcome per case.
        git_rev: The commit the run was made from.

    Returns:
        A JSON-serializable report.

    Raises:
        ValueError: If there are no outcomes to summarize.
    """
    total = len(outcomes)
    if total == 0:
        raise ValueError("no cases to summarize")
    correct = sum(o.status == "correct" for o in outcomes)
    rejected = sum(o.error_category == "validation" for o in outcomes)
    errors = Counter(o.error_category for o in outcomes if o.status == "error")
    return {
        "git_rev": git_rev,
        "total": total,
        "execution_accuracy": round(correct / total, 3),
        "clarification_precision": clarification_precision(outcomes),
        "clarification_recall": clarification_recall(outcomes),
        "validation_rejection_rate": round(rejected / total, 3),
        "errors_by_category": dict(errors),
        "recovery_by_category": recovery_by_category(outcomes),
        "ambiguity": ambiguity_metrics(outcomes),
        "charts": chart_outcomes(outcomes),
        "median_latency_ms": statistics.median([o.latency_ms for o in outcomes]),
        "tokens_per_question": round(sum(o.tokens for o in outcomes) / total, 1),
        "cases": [asdict(o) for o in outcomes],
    }


def save_report(report: dict[str, Any], runs_dir: Path) -> Path:
    """Write the report as JSON, named by UTC time and git revision.

    Args:
        report: The report from `summarize`.
        runs_dir: Directory to write into. Created if missing.

    Returns:
        The path of the written file.
    """
    runs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = runs_dir / f"{stamp}_{report['git_rev']}.json"
    path.write_text(json.dumps(report, indent=2, default=str) + "\n")
    return path


def current_git_rev() -> str:
    """Return the short hash of HEAD, or ``unknown`` outside a git checkout.

    Returns:
        The short commit hash, or ``"unknown"``.
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return out.stdout.strip()


def recovery_by_category(outcomes: list[CaseOutcome]) -> dict[str, dict[str, int]]:
    """Count, per first-failure category, how many cases the loop recovered.

    Args:
        outcomes: One outcome per case.

    Returns:
        A mapping from first-failure category to ``failed_first``,
        ``recovered``, and ``recovery_rate`` as a percentage (0 to 100).
    """
    stats: dict[str, dict[str, int]] = {}
    for o in outcomes:
        if o.first_failure is None:
            continue
        bucket = stats.setdefault(o.first_failure, {"failed_first": 0, "recovered": 0})
        bucket["failed_first"] += 1
        if o.status == "correct":
            bucket["recovered"] += 1
    for bucket in stats.values():
        bucket["recovery_rate"] = round(100 * bucket["recovered"] / bucket["failed_first"])
    return stats


def ambiguity_metrics(outcomes: list[CaseOutcome]) -> dict[str, float | int | None]:
    """Measure both sides of asking: did we ask when we should, and did we avoid
    asking when we shouldn't.

    Args:
        outcomes: One outcome per case.

    Returns:
        ``clarify_cases``, ``clarify_recall``, and ``false_clarification_rate``.
    """
    clarify = [o for o in outcomes if o.expects == "clarify"]
    answerable = [o for o in outcomes if o.expects == "sql"]

    def ratio(part: int, whole: int) -> float | None:
        return round(part / whole, 3) if whole else None

    return {
        "clarify_cases": len(clarify),
        "clarify_recall": ratio(sum(o.clarified for o in clarify), len(clarify)),
        "false_clarification_rate": ratio(sum(o.clarified for o in answerable), len(answerable)),
    }
