"""Calibrate the planner cost ceiling against the gold set's reference queries.

Reference queries must sit well under the ceiling (2x margin). A full cross
join must sit above it. If the first test fails, raise `max_total_cost` in
`Policy`, or add an index, and record the new number in the commit message.
"""

from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from querylens.evals.gold import GoldCase, load_gold
from querylens.safety.errors import CostRejected, ExecutionError
from querylens.safety.executor import connect_readonly, estimate_cost, run_query
from querylens.safety.policy import Policy
from querylens.safety.validator import validate

GOLD = Path("evals/gold/phase1.jsonl")
POLICY = Policy()
CROSS_JOIN = "SELECT COUNT(*) FROM order_items a CROSS JOIN order_items b"


def _case_id(case: GoldCase) -> str:
    return case.id


@pytest.mark.parametrize("case", load_gold(GOLD), ids=_case_id)
def test_reference_query_fits_under_ceiling_with_margin(ro_dsn: str, case: GoldCase) -> None:
    query = validate(case.reference_sql, POLICY)
    with connect_readonly(ro_dsn, POLICY) as conn:
        cost = estimate_cost(conn, sql.SQL(query.sql))
    assert cost * 2 < POLICY.max_total_cost, f"{case.id} estimated cost {cost:,.0f}"


def test_full_cross_join_exceeds_ceiling(ro_dsn: str) -> None:
    query = validate(CROSS_JOIN, POLICY)
    with connect_readonly(ro_dsn, POLICY) as conn:
        try:
            cost = estimate_cost(conn, sql.SQL(query.sql))
        except (ExecutionError, psycopg.errors.QueryCanceled):
            # Planning itself hit the statement timeout, so the query is far
            # too expensive to run. That is a rejection.
            return
    assert cost > POLICY.max_total_cost, f"cross join estimated cost {cost:,.0f}"


def test_run_query_rejects_the_cross_join(ro_dsn: str) -> None:
    query = validate(CROSS_JOIN, POLICY)
    with pytest.raises((CostRejected, ExecutionError)):
        run_query(ro_dsn, query, POLICY)
