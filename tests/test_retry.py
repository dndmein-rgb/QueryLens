"""Correction-loop tests. These run offline: the LLM is scripted, the schema is stubbed."""

import json
from collections.abc import Mapping
from datetime import date

from querylens.app import make_graph
from querylens.llm import ScriptedLLM
from querylens.pipeline.graph import answer
from querylens.pipeline.policy import RetryPolicy

STUB_SCHEMA = "regions\n  id int PK\n  name text"
UNUSED_DSN = "postgresql://unused"
TODAY = date(2026, 7, 1)


def _reply(sql: str) -> str:
    return json.dumps({"sql": sql, "explanation": "x", "assumptions": []})


def test_validation_failure_stops_at_the_attempt_budget() -> None:
    llm = ScriptedLLM(
        [
            _reply("DROP TABLE regions"),
            _reply("DELETE FROM regions"),
            _reply("DELETE FROM regions"),
        ]
    )
    graph = make_graph(
        dsn=UNUSED_DSN,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        retry=RetryPolicy(max_attempts=3),
    )
    result = answer(graph, "anything", TODAY)
    assert result.error_category == "validation"
    assert result.attempts == 3
    assert len(llm.calls) == 3


def test_attempts_never_exceed_the_configured_maximum() -> None:
    llm = ScriptedLLM(["bad"] * 10)
    graph = make_graph(
        dsn=UNUSED_DSN,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        retry=RetryPolicy(max_attempts=2),
    )
    result = answer(graph, "anything", TODAY)
    assert result.attempts == 2
    assert len(llm.calls) == 2


def test_token_budget_stops_the_loop() -> None:
    from querylens.llm import LLMResponse

    class Expensive:
        def __init__(self) -> None:
            self.calls = 0

        def complete(
            self,
            system: str,
            user: str,
            metadata: Mapping[str, str | int] | None = None,
        ) -> LLMResponse:
            self.calls += 1
            return LLMResponse(text="bad", input_tokens=500, output_tokens=500)

    llm = Expensive()
    graph = make_graph(
        dsn=UNUSED_DSN,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        retry=RetryPolicy(max_attempts=10, token_budget=1500),
    )
    result = answer(graph, "anything", TODAY)
    assert llm.calls == 2
    assert result.tokens >= 1500


def test_timeout_is_never_retried() -> None:
    policy = RetryPolicy()
    assert policy.should_retry("timeout", attempts=1, tokens=0) is False


def test_permission_is_never_retried() -> None:
    policy = RetryPolicy()
    assert policy.should_retry("permission", attempts=1, tokens=0) is False


def test_cost_is_retried_at_most_once() -> None:
    policy = RetryPolicy(max_attempts=5)
    assert policy.should_retry("cost", attempts=1, tokens=0) is True
    assert policy.should_retry("cost", attempts=2, tokens=0) is False


def test_attempt_log_records_each_failure_category() -> None:
    llm = ScriptedLLM(["not json", _reply("DELETE FROM regions")])
    graph = make_graph(
        dsn=UNUSED_DSN,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        retry=RetryPolicy(max_attempts=2),
    )
    result = answer(graph, "anything", TODAY)
    categories = [record.error_category for record in result.attempt_log]
    assert categories == ["generation", "validation"]


def test_second_prompt_carries_the_correction() -> None:
    llm = ScriptedLLM([_reply("DELETE FROM regions"), _reply("DELETE FROM regions")])
    graph = make_graph(
        dsn=UNUSED_DSN,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        retry=RetryPolicy(max_attempts=2),
    )
    answer(graph, "anything", TODAY)
    _, first_user = llm.calls[0]
    _, second_user = llm.calls[1]
    assert "previous attempt failed" not in first_user
    assert "previous attempt failed" in second_user


def test_recovery_counts_cases_fixed_by_retry() -> None:
    from querylens.evals.runner import CaseOutcome, recovery_by_category

    outcomes = [
        CaseOutcome("a", "easy", "correct", None, "SELECT 1", 10.0, 50, 2, "generation"),
        CaseOutcome("b", "easy", "error", "generation", None, 10.0, 50, 3, "generation"),
        CaseOutcome("c", "easy", "correct", None, "SELECT 1", 10.0, 20, 1, None),
    ]
    stats = recovery_by_category(outcomes)
    assert stats == {
        "generation": {"failed_first": 2, "recovered": 1, "recovery_rate": 50},
    }
