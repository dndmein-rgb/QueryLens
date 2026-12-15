"""Gold-set loading. Each case is one JSON object per line (JSONL)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

#: What a correct pipeline does with the case. ``sql`` means an answer,
#: ``clarify`` means the pipeline should ask the user one question.
Expectation = Literal["sql", "clarify"]
VALID_EXPECTS: frozenset[str] = frozenset({"sql", "clarify"})


@dataclass(frozen=True)
class GoldCase:
    """One evaluation case.

    Attributes:
        id: A unique, stable identifier. Reports refer to cases by this id.
        category: A grouping label such as ``easy``, ``date_range``, or ``ambiguity``.
        question: The natural-language question put to the pipeline.
        reference_sql: The hand-written correct query. Its result is the oracle.
            For ``clarify`` cases it documents the intended meaning and is not compared.
        ordered: True if row order is part of the answer, such as a time series.
        expects: Whether the correct behaviour is an answer or a clarifying question.
        wants_chart: True if a chart should be drawn or explained for this case.
    """

    id: str
    category: str
    question: str
    reference_sql: str
    ordered: bool = False
    expects: Expectation = "sql"
    wants_chart: bool = False


def load_gold(path: Path) -> list[GoldCase]:
    """Read and validate a JSONL gold file.

    Args:
        path: Path to the ``.jsonl`` file.

    Returns:
        The cases in file order.

    Raises:
        ValueError: If a line is malformed, an expectation is unknown,
            or two cases share an id.
    """
    cases: list[GoldCase] = []
    seen: set[str] = set()
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = GoldCase(**json.loads(line))
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError(f"{path}:{line_no}: malformed gold case: {exc}") from exc
        if case.expects not in VALID_EXPECTS:
            raise ValueError(f"{path}:{line_no}: unknown expects {case.expects!r}")
        if case.id in seen:
            raise ValueError(f"{path}:{line_no}: duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return cases
