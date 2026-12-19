"""Compare a new eval run with the committed baseline and fail on regression.

The gate reads the most recent run in the directory as the baseline unless
one is named explicitly. A run fails the gate if execution accuracy drops by
more than the allowed margin.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MARGIN = 0.02
BASELINE_FILE = "baseline.json"


class GateError(Exception):
    """The gate could not run, for example because no baseline exists."""


@dataclass(frozen=True)
class GateResult:
    passed: bool
    baseline_accuracy: float
    current_accuracy: float
    margin: float

    @property
    def delta(self) -> float:
        return self.current_accuracy - self.baseline_accuracy

    def message(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        return (
            f"{verdict}: execution accuracy {self.current_accuracy:.1%} "
            f"vs baseline {self.baseline_accuracy:.1%} "
            f"(change {self.delta:+.1%}, allowed drop {self.margin:.1%})"
        )


def load_report(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GateError(f"cannot read report {path}: {exc}") from exc


def baseline_path(runs_dir: Path) -> Path:
    """The committed baseline. Promoting a run is an explicit act, not automatic."""
    return runs_dir / BASELINE_FILE


def latest_run(runs_dir: Path, exclude: Path | None = None) -> Path | None:
    candidates = sorted(
        p for p in runs_dir.glob("*.json") if p.name != BASELINE_FILE and p != exclude
    )
    return candidates[-1] if candidates else None


def evaluate(current: dict, baseline: dict, margin: float = DEFAULT_MARGIN) -> GateResult:
    """Pass unless accuracy dropped by more than the margin.

    An improvement always passes. The margin absorbs model nondeterminism;
    set it from the observed spread across repeated runs, not guessed.
    """
    if margin < 0:
        raise GateError("margin must not be negative")
    base = float(baseline["execution_accuracy"])
    cur = float(current["execution_accuracy"])
    return GateResult(
        passed=cur >= base - margin,
        baseline_accuracy=base,
        current_accuracy=cur,
        margin=margin,
    )


def run_gate(
    runs_dir: Path,
    current_path: Path,
    margin: float = DEFAULT_MARGIN,
) -> GateResult:
    """Compare a report with the committed baseline.

    Raises:
        GateError: If the baseline is missing or the reports are unreadable.
    """
    base_file = baseline_path(runs_dir)
    if not base_file.exists():
        raise GateError(
            f"no baseline at {base_file}. Promote a reviewed run with: querylens eval --promote"
        )
    return evaluate(load_report(current_path), load_report(base_file), margin)
