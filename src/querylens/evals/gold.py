"""Gold-set loading. Each case is one JSON object per line (JSONL)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class GoldCase:
    """One evaluation case.

    Attributes:
        id: A unique, stable identifier.
        category: A grouping label such as ``easy``, ``date_range``, or ``trap``.
        question: The natural-language question put to the pipeline.
        reference_sql: The hand-written correct query. Its result is the oracle.
            For clarify cases this is the query that would apply after the user
            picks the correct option.
        ordered: True if row order is part of the answer.
        expect: ``"sql"`` if the model should answer, ``"clarify"`` if it should ask.
    """

    id: str
    category: str
    question: str
    reference_sql: str
    ordered: bool = False
    expect: Literal["sql", "clarify"] = "sql"


def load_gold(path: Path) -> list[GoldCase]:
    """Read and validate a JSONL gold file.

    Args:
        path: Path to the ``.jsonl`` file.

    Returns:
        The cases in file order.

    Raises:
        ValueError: If a line is malformed or two cases share an id.
    """
    cases: list[GoldCase] = []
    seen: set[str] = set()
    for line_no, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = GoldCase(**json.loads(line))
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError(f"{path}:{line_no}: malformed gold case: {exc}") from exc
        if case.id in seen:
            raise ValueError(f"{path}:{line_no}: duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return cases
