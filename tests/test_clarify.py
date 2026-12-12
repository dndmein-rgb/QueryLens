"""Ambiguity handling tests. Offline: the LLM is scripted, the schema is stubbed."""

import json
from datetime import date

from querylens.app import make_graph
from querylens.llm import ScriptedLLM
from querylens.pipeline.graph import answer
from querylens.pipeline.output import GenerationError, parse_output
from querylens.pipeline.session import SessionMemory, normalize_question

STUB_SCHEMA = "regions\n  id int PK\n  name text"
UNUSED_DSN = "postgresql://unused"
TODAY = date(2026, 7, 1)

CLARIFY = json.dumps(
    {
        "type": "clarification",
        "question": "Home region or order region?",
        "options": ["Home region", "Order region"],
    }
)
SQL = json.dumps(
    {
        "type": "sql",
        "sql": "SELECT COUNT(*) AS n FROM regions",
        "explanation": "Counts regions.",
        "assumptions": [],
    }
)


def test_parse_accepts_sql_branch() -> None:
    assert parse_output(SQL).type == "sql"


def test_parse_accepts_clarification_branch() -> None:
    assert parse_output(CLARIFY).type == "clarification"


def test_reply_with_both_shapes_is_rejected() -> None:
    mixed = json.dumps(
        {
            "type": "sql",
            "sql": "SELECT 1",
            "explanation": "x",
            "assumptions": [],
            "question": "also?",
        }
    )
    try:
        parse_output(mixed)
    except GenerationError:
        return
    raise AssertionError("mixed shape should be rejected")


def test_clarification_needs_two_options() -> None:
    one_option = json.dumps({"type": "clarification", "question": "q?", "options": ["only"]})
    try:
        parse_output(one_option)
    except GenerationError:
        return
    raise AssertionError("single-option clarification should be rejected")


def test_clarification_never_reaches_the_validator() -> None:
    llm = ScriptedLLM([CLARIFY])
    graph = make_graph(dsn=UNUSED_DSN, llm=llm, schema_loader=lambda: STUB_SCHEMA)
    result = answer(graph, "How many customers live in each region?", TODAY)
    assert result.clarification is not None
    assert result.sql is None
    assert result.error is None
    assert len(llm.calls) == 1


def test_clarification_is_not_retried() -> None:
    llm = ScriptedLLM([CLARIFY, SQL])
    graph = make_graph(dsn=UNUSED_DSN, llm=llm, schema_loader=lambda: STUB_SCHEMA)
    answer(graph, "anything", TODAY)
    assert len(llm.calls) == 1


def test_session_answer_is_sent_to_the_model() -> None:
    llm = ScriptedLLM([SQL])
    graph = make_graph(dsn=UNUSED_DSN, llm=llm, schema_loader=lambda: STUB_SCHEMA)
    answer(
        graph,
        "How many customers live in each region?",
        TODAY,
        session_answers={"how many customers live in each region?": "Home region"},
    )
    _, user = llm.calls[0]
    assert "Session answers the user already gave" in user
    assert "Home region" in user


def test_session_memory_normalizes_question_keys() -> None:
    memory = SessionMemory()
    memory.remember("How many  customers live in each region?", "Home region")
    assert memory.as_prompt_context() == {
        normalize_question("how many customers live in each region?"): "Home region"
    }


def test_session_memory_rejects_empty_answers() -> None:
    try:
        SessionMemory().remember("q", "   ")
    except ValueError:
        return
    raise AssertionError("empty answer should be rejected")
