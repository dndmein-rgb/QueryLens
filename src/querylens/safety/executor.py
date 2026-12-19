"""Run a validated query with a row limit, a cost check, and session guards.

This module assumes the validator has already approved the SQL. It still
enforces its own limits, because the database role and session settings must
hold even if the validator has a bug.

All SQL is composed with `psycopg.sql`, so the query text is typed as
`LiteralString` fragments and runtime values are passed as `sql.Literal`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import errors as pg_errors
from psycopg import sql

from querylens.safety.errors import CostRejected, ExecutionError
from querylens.safety.policy import Policy
from querylens.safety.pools import PoolRegistry, default_registry
from querylens.safety.validator import ValidatedQuery


@dataclass(frozen=True)
class QueryResult:
    """The outcome of one successful execution.

    Attributes:
        columns: Column names in output order.
        rows: Up to `row_limit` rows, as tuples of Python values.
        truncated: True if the query had more rows than `row_limit`.
        elapsed_ms: Wall-clock execution time, excluding the cost check.
        estimated_cost: The planner's total cost estimate.
    """

    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool
    elapsed_ms: float
    estimated_cost: float


def connect_readonly(dsn: str, policy: Policy | None = None) -> psycopg.Connection[Any]:
    """Open a direct connection whose session refuses writes and enforces timeouts.

    Used by the CLI, evals, and any caller without a pool registry.
    """
    policy = policy or Policy()
    options = (
        "-c default_transaction_read_only=on "
        f"-c statement_timeout={policy.statement_timeout_ms} "
        f"-c idle_in_transaction_session_timeout={policy.idle_timeout_ms}"
    )
    return psycopg.connect(dsn, options=options, connect_timeout=5)


@contextmanager
def _checkout(
    dsn: str,
    policy: Policy,
    registry: PoolRegistry | None,
) -> Iterator[psycopg.Connection[Any]]:
    """Yield a read-only connection from the pool when one is available, else a direct one."""
    active = registry or default_registry()
    if active is not None:
        with active.connection(dsn) as conn:
            yield conn
    else:
        with connect_readonly(dsn, policy) as conn:
            yield conn


def _wrap(query: ValidatedQuery, policy: Policy) -> sql.Composed:
    """Wrap the query so the database returns at most `row_limit + 1` rows."""
    return sql.SQL("SELECT * FROM ({}) AS q LIMIT {}").format(
        sql.SQL(query.sql),
        sql.Literal(policy.row_limit + 1),
    )


def _total_cost_from_plan(raw: object) -> float:
    """Extract the top-level total cost from an `EXPLAIN (FORMAT JSON)` result."""
    plan: object = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(plan, list) or not plan:
        raise ExecutionError("database", "unexpected EXPLAIN output: not a non-empty list")
    top: object = plan[0]
    if not isinstance(top, dict):
        raise ExecutionError("database", "unexpected EXPLAIN output: entry is not an object")
    node: object = top.get("Plan")
    if not isinstance(node, dict):
        raise ExecutionError("database", "unexpected EXPLAIN output: missing Plan object")
    cost: object = node.get("Total Cost")
    if not isinstance(cost, int | float):
        raise ExecutionError("database", "unexpected EXPLAIN output: Total Cost is not a number")
    return float(cost)


def estimate_cost(conn: psycopg.Connection[Any], statement: sql.Composable) -> float:
    """Ask the planner for the total cost of a statement without running it."""
    explain = sql.SQL("EXPLAIN (FORMAT JSON) {}").format(statement)
    row = conn.execute(explain).fetchone()
    if row is None:
        raise ExecutionError("database", "EXPLAIN returned no rows")
    return _total_cost_from_plan(row[0])


def run_query(
    dsn: str,
    query: ValidatedQuery,
    policy: Policy | None = None,
    registry: PoolRegistry | None = None,
) -> QueryResult:
    """Execute a validated query under the policy's limits.

    Args:
        dsn: A libpq connection string for the read-only role.
        query: A query that has passed `validate`.
        policy: The limits to apply. Defaults to `Policy()`.
        registry: Pool registry to use. Defaults to the process-wide registry
            when one is set, otherwise a direct connection is opened.

    Returns:
        A `QueryResult` with rows, columns, truncation, and timing.

    Raises:
        CostRejected: If the estimated cost exceeds `max_total_cost`.
        ExecutionError: With `category` set to ``timeout``, ``permission``,
            ``syntax``, ``database``, depending on the database error.
    """
    policy = policy or Policy()
    statement = _wrap(query, policy)

    try:
        with _checkout(dsn, policy, registry) as conn:
            cost = estimate_cost(conn, statement)
            if cost > policy.max_total_cost:
                raise CostRejected(cost, policy.max_total_cost)

            started = time.perf_counter()
            cursor = conn.execute(statement)
            columns = tuple(col.name for col in cursor.description or ())
            fetched = cursor.fetchall()
            elapsed_ms = (time.perf_counter() - started) * 1000
    except ExecutionError:
        raise
    except pg_errors.QueryCanceled as exc:
        raise ExecutionError("timeout", str(exc)) from exc
    except pg_errors.InsufficientPrivilege as exc:
        raise ExecutionError("permission", str(exc)) from exc
    except pg_errors.SyntaxError as exc:
        raise ExecutionError("syntax", str(exc)) from exc
    except psycopg.Error as exc:
        raise ExecutionError("database", str(exc)) from exc

    truncated = len(fetched) > policy.row_limit
    rows = tuple(tuple(row) for row in fetched[: policy.row_limit])
    return QueryResult(
        columns=columns,
        rows=rows,
        truncated=truncated,
        elapsed_ms=round(elapsed_ms, 2),
        estimated_cost=cost,
    )
