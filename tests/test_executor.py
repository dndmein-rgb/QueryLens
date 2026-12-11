"""Executor tests: limits and role enforcement must hold without the validator.

`_unvalidated` builds a ValidatedQuery directly. That is acceptable only in
tests that prove a lower layer defends itself when the layer above fails.
"""

import time
from typing import LiteralString

import psycopg
import pytest

from querylens.safety.errors import CostRejected, ExecutionError
from querylens.safety.executor import connect_readonly, run_query
from querylens.safety.policy import Policy
from querylens.safety.validator import ValidatedQuery, validate


def _unvalidated(sql_text: LiteralString) -> ValidatedQuery:
    """Wrap SQL as a ValidatedQuery without checking it. Tests only."""
    return ValidatedQuery(sql=sql_text, tables=frozenset(), functions=frozenset())


def test_row_limit_truncates_and_reports_it(ro_dsn: str) -> None:
    policy = Policy(row_limit=3)
    result = run_query(ro_dsn, validate("SELECT id FROM customers", policy), policy)
    assert len(result.rows) == 3
    assert result.truncated is True


def test_small_result_is_not_truncated(ro_dsn: str) -> None:
    result = run_query(ro_dsn, validate("SELECT id FROM regions"))
    assert len(result.rows) == 5
    assert result.truncated is False
    assert result.columns == ("id",)


def test_cost_ceiling_rejects_before_execution(ro_dsn: str) -> None:
    policy = Policy(max_total_cost=0.0)
    with pytest.raises(CostRejected) as info:
        run_query(ro_dsn, validate("SELECT * FROM orders", policy), policy)
    assert info.value.category == "cost"


def test_statement_timeout_stops_slow_query_without_the_validator(ro_dsn: str) -> None:
    """pg_sleep is denied by the validator. Bypass it: the timeout must still hold."""
    policy = Policy(statement_timeout_ms=50)
    started = time.perf_counter()
    with pytest.raises(ExecutionError) as info:
        run_query(ro_dsn, _unvalidated("SELECT pg_sleep(5)"), policy)
    elapsed = time.perf_counter() - started

    assert info.value.category == "timeout"
    # The sleep is 5 s. Anything near that means the timeout did not fire.
    assert elapsed < 4


def test_read_only_session_blocks_writes_even_without_the_validator(ro_dsn: str) -> None:
    """Bypass the validator on purpose. The session must still refuse the write."""
    with connect_readonly(ro_dsn) as conn, pytest.raises(psycopg.Error):
        conn.execute("INSERT INTO regions (name, country) VALUES ('Mars', 'XX')")


def test_executor_surfaces_database_refusal_of_a_write(ro_dsn: str) -> None:
    """Full executor path with a write that the validator would have refused.

    `nextval` advances a sequence, which is a write. The read-only transaction
    or the role's missing sequence privilege must stop it. Either way the
    executor must report an ExecutionError rather than succeed.
    """
    with pytest.raises(ExecutionError) as info:
        run_query(ro_dsn, _unvalidated("SELECT nextval('regions_id_seq')"))
    assert info.value.category in {"permission", "database"}
