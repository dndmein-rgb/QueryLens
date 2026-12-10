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
        status: ``correct``, ``wrong_result``, or ``error``.
        error_category: The pipeline's error category, or None.
        predicted_sql: The SQL the model produced, or None.
        latency_ms: End-to-end time for the question.
        tokens: Generation tokens used.
    """

    case_id: str
    category: str
    status: str
    error_category: str | None
    predicted_sql: str | None
    latency_ms: float
    tokens: int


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


def _run_case(graph: PipelineGraph, settings: Settings, case: GoldCase) -> CaseOutcome:
    """Score one case against its reference result.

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
    if result.error is not None:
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
    )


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
        "validation_rejection_rate": round(rejected / total, 3),
        "errors_by_category": dict(errors),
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
