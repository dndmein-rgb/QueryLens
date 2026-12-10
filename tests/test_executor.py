"""Tests for the executor: truncation, cost ceiling, timeout, and role enforcement."""

import psycopg
import pytest

from querylens.safety.errors import CostRejected, ExecutionError
from querylens.safety.executor import connect_readonly, run_query
from querylens.safety.policy import Policy
from querylens.safety.validator import validate


def test_row_limit_truncates_and_reports_it(ro_dsn):
    policy = Policy(row_limit=3)
    result = run_query(ro_dsn, validate("SELECT id FROM customers", policy), policy)
    assert len(result.rows) == 3
    assert result.truncated is True


def test_small_result_is_not_truncated(ro_dsn):
    result = run_query(ro_dsn, validate("SELECT id FROM regions"))
    assert len(result.rows) == 5
    assert result.truncated is False
    assert result.columns == ("id",)


def test_cost_ceiling_rejects_before_execution(ro_dsn):
    policy = Policy(max_total_cost=0.0)
    with pytest.raises(CostRejected) as info:
        run_query(ro_dsn, validate("SELECT * FROM orders", policy), policy)
    assert info.value.category == "cost"


def test_timeout_returns_a_clean_error(ro_dsn):
    # A cross join of order_items with itself runs far longer than 50 ms.
    # The cost ceiling is raised so the timeout, not the cost check, fires.
    policy = Policy(statement_timeout_ms=50, max_total_cost=1e18)
    query = validate("SELECT COUNT(*) FROM order_items a CROSS JOIN order_items b", policy)
    with pytest.raises(ExecutionError) as info:
        run_query(ro_dsn, query, policy)
    assert info.value.category == "timeout"


def test_read_only_session_blocks_writes_even_without_the_validator(ro_dsn):
    """Bypass the validator on purpose. The database must still refuse the write."""
    with connect_readonly(ro_dsn) as conn, pytest.raises(psycopg.Error):
        conn.execute("INSERT INTO regions (name, country) VALUES ('Mars', 'XX')")
