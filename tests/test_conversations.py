"""Offline tests for multi-turn scoring. The LLM is scripted and the DSN is unreachable."""

from pathlib import Path

from querylens.evals.conversations import (
    ConversationOutcome,
    Turn,
    TurnOutcome,
    is_consistent,
    load_conversations,
    summarize,
)

CONVERSATIONS = Path("evals/gold/conversations.jsonl")


def test_gold_file_loads_and_has_at_least_three_conversations() -> None:
    cases = load_conversations(CONVERSATIONS)
    assert len(cases) >= 3


def test_every_clarify_turn_has_a_pick() -> None:
    for case in load_conversations(CONVERSATIONS):
        for turn in case.turns:
            if turn.expects == "clarify":
                assert turn.pick


def test_consistent_follow_up_keeps_metric_table_and_aggregate() -> None:
    turn = Turn("q", "sql", metric_tables=("payments",), metric_function="sum")
    sql = "SELECT DATE_TRUNC('month', paid_at), SUM(amount) FROM payments GROUP BY 1"
    assert is_consistent(sql, turn)


def test_swapped_metric_table_is_inconsistent() -> None:
    turn = Turn("q", "sql", metric_tables=("payments",), metric_function="sum")
    sql = "SELECT COUNT(*) FROM orders"
    assert not is_consistent(sql, turn)


def test_swapped_aggregate_is_inconsistent() -> None:
    turn = Turn("q", "sql", metric_tables=("payments",), metric_function="sum")
    sql = "SELECT COUNT(*) FROM payments"
    assert not is_consistent(sql, turn)


def test_summary_reports_consistency_rate() -> None:
    passing = ConversationOutcome("a", [TurnOutcome("q", "sql", "sql", "SELECT 1", True, None)])
    failing = ConversationOutcome("b", [TurnOutcome("q", "sql", "sql", "SELECT 1", False, None)])
    report = summarize([passing, failing])
    assert report["consistency_rate"] == 0.5
    assert report["conversations_passed"] == 1
