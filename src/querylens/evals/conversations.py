"""Multi-turn evaluation: run conversations and score metric consistency.

A follow-up is consistent when its SQL still uses the metric's tables and
aggregate. Filters and groupings may change, because follow-ups are meant to
add them. Swapping the metric table or aggregate is a consistency failure.

A clarify turn is scored twice: the question must trigger a clarification, and
the scripted answer must lead to SQL on the next turn.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from querylens.app import make_graph
from querylens.config import Settings
from querylens.llm import LLM
from querylens.pipeline.conversation import Conversation
from querylens.pipeline.session import MemorySessionStore
from querylens.safety.validator import validate

CONVERSATIONS = Path("evals/gold/conversations.jsonl")
REFERENCE_DATE = date(2026, 7, 1)


@dataclass(frozen=True)
class Turn:
    """One scripted turn.

    Attributes:
        question: The text the user sends.
        expects: ``sql`` or ``clarify``.
        pick: For ``clarify`` turns, the reply sent back (a 1-based option number).
        metric_tables: For ``sql`` turns that continue a metric, the tables
            the metric must still use. Empty means no consistency check.
        metric_function: The aggregate the metric must still use, such as ``sum``.
    """

    question: str
    expects: str
    pick: str | None = None
    metric_tables: tuple[str, ...] = ()
    metric_function: str | None = None


@dataclass(frozen=True)
class ConversationCase:
    """One scripted conversation."""

    id: str
    turns: tuple[Turn, ...]


@dataclass
class TurnOutcome:
    """What happened on one turn."""

    question: str
    expects: str
    actual: str
    sql: str | None
    consistent: bool | None
    error_category: str | None


@dataclass
class ConversationOutcome:
    """The scored result for one conversation."""

    id: str
    turns: list[TurnOutcome] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(t.actual == t.expects and t.consistent is not False for t in self.turns)


def load_conversations(path: Path) -> list[ConversationCase]:
    """Read and validate the conversation gold file.

    Raises:
        ValueError: If a line is malformed, a turn has an unknown ``expects``,
            or a clarify turn has no ``pick``.
    """
    cases: list[ConversationCase] = []
    seen: set[str] = set()
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw: dict[str, Any] = json.loads(line)
            turns = tuple(Turn(**t) for t in raw["turns"])
        except (json.JSONDecodeError, TypeError, KeyError) as exc:
            raise ValueError(f"{path}:{line_no}: malformed conversation: {exc}") from exc
        for turn in turns:
            if turn.expects not in {"sql", "clarify"}:
                raise ValueError(f"{path}:{line_no}: unknown expects {turn.expects!r}")
            if turn.expects == "clarify" and turn.pick is None:
                raise ValueError(f"{path}:{line_no}: clarify turn needs a pick")
        if raw["id"] in seen:
            raise ValueError(f"{path}:{line_no}: duplicate conversation id {raw['id']!r}")
        seen.add(raw["id"])
        cases.append(ConversationCase(id=raw["id"], turns=turns))
    return cases


def fingerprint(sql: str) -> tuple[frozenset[str], frozenset[str]]:
    """Return (tables, functions) for a query, using the same validator that guards execution."""
    validated = validate(sql)
    return validated.tables, validated.functions


def is_consistent(sql: str, turn: Turn) -> bool:
    """A follow-up keeps the metric if it still uses the metric's tables and aggregate."""
    tables, functions = fingerprint(sql)
    if not set(turn.metric_tables) <= tables:
        return False
    return turn.metric_function is None or turn.metric_function in functions


def run_conversation(settings: Settings, llm: LLM, case: ConversationCase) -> ConversationOutcome:
    """Drive one conversation turn by turn with a fresh session."""
    graph = make_graph(
        dsn=settings.readonly_dsn,
        llm=llm,
        policy=settings.policy,
        sample_allowlist=settings.sample_allowlist,
    )
    conversation = Conversation(graph, MemorySessionStore(), today=REFERENCE_DATE)
    outcome = ConversationOutcome(id=case.id)

    for turn in case.turns:
        result = conversation.ask(turn.question)
        actual = "clarify" if result.clarification_question is not None else "sql"

        consistent: bool | None = None
        if actual == "sql" and result.sql and turn.metric_tables:
            consistent = is_consistent(result.sql, turn)

        outcome.turns.append(
            TurnOutcome(
                question=turn.question,
                expects=turn.expects,
                actual=actual,
                sql=result.sql,
                consistent=consistent,
                error_category=result.error_category,
            )
        )

        # Answer the clarification, then score the follow-up as its own SQL turn.
        if actual == "clarify":
            reply = turn.pick or "1"
            follow = conversation.ask(reply)
            follow_actual = "clarify" if follow.clarification_question is not None else "sql"
            outcome.turns.append(
                TurnOutcome(
                    question=reply,
                    expects="sql",
                    actual=follow_actual,
                    sql=follow.sql,
                    consistent=None,
                    error_category=follow.error_category,
                )
            )
    return outcome


def summarize(outcomes: list[ConversationOutcome]) -> dict[str, Any]:
    """Headline numbers for the multi-turn run."""
    follow_ups = [t for o in outcomes for t in o.turns if t.consistent is not None]
    consistent = sum(1 for t in follow_ups if t.consistent)
    return {
        "conversations": len(outcomes),
        "conversations_passed": sum(o.passed for o in outcomes),
        "consistency_rate": round(consistent / len(follow_ups), 3) if follow_ups else None,
        "outcomes": [
            {"id": o.id, "passed": o.passed, "turns": [asdict(t) for t in o.turns]}
            for o in outcomes
        ],
    }
