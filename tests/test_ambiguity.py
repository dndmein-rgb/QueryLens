"""Ambiguity tests. Offline: the LLM is scripted and the schema is stubbed.

The DSN is unreachable on purpose. If a clarification ever reached execution,
these tests would fail with a database error instead of passing.
"""

import json
from datetime import date

import pytest

from querylens.app import make_graph
from querylens.llm import ScriptedLLM
from querylens.pipeline.graph import answer
from querylens.pipeline.output import (
    Clarification,
    GeneratedQuery,
    GenerationError,
    parse_reply,
)

STUB_SCHEMA = "regions\n  id int PK\n  name text"
UNUSED_DSN = "postgresql://unused"
TODAY = date(2026, 7, 1)

CLARIFY = json.dumps(
    {
        "kind": "clarify",
        "question": "Which region?",
        "options": ["Sales region", "Home region"],
    }
)
DROP = json.dumps(
    {"kind": "sql", "sql": "DROP TABLE regions", "explanation": "x", "assumptions": []}
)


def _llm_graph(llm: ScriptedLLM):
    return make_graph(dsn=UNUSED_DSN, llm=llm, schema_loader=lambda: STUB_SCHEMA)


def test_parse_reply_returns_a_clarification() -> None:
    assert isinstance(parse_reply(CLARIFY), Clarification)


def test_parse_reply_defaults_missing_kind_to_sql() -> None:
    reply = parse_reply('{"sql": "SELECT 1", "explanation": "x", "assumptions": []}')
    assert isinstance(reply, GeneratedQuery)


def test_clarification_cannot_carry_sql() -> None:
    with pytest.raises(GenerationError):
        parse_reply('{"kind": "clarify", "question": "q", "sql": "SELECT 1"}')


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(GenerationError):
        parse_reply('{"kind": "chart", "question": "q"}')


def test_clarification_is_returned_without_sql_or_error() -> None:
    result = answer(_llm_graph(ScriptedLLM([CLARIFY])), "How many orders per region?", TODAY)
    assert result.clarification_question == "Which region?"
    assert result.clarification_options == ("Sales region", "Home region")
    assert result.sql is None
    assert result.rows == ()
    assert result.error is None


def test_clarification_is_not_retried() -> None:
    llm = ScriptedLLM([CLARIFY, CLARIFY])
    answer(_llm_graph(llm), "anything", TODAY)
    assert len(llm.calls) == 1


def test_clarifications_from_the_session_reach_the_prompt() -> None:
    llm = ScriptedLLM([DROP])
    answer(
        _llm_graph(llm),
        "How many orders per region?",
        TODAY,
        clarifications=["Use the customer home region."],
    )
    _, user = llm.calls[0]
    assert "Use the customer home region." in user
