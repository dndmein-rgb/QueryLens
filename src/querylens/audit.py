"""Append-only audit records for every question.

One row per question, written whether the question was answered, asked back,
failed, rejected by validation, or refused by the daily cap. Result rows are
never recorded.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg

Connect = Callable[[], AbstractContextManager[psycopg.Connection[Any]]]

#: Outcomes a row may carry. Matches the CHECK constraint in 05_audit.sql.
OUTCOMES = frozenset({"answered", "clarify", "error", "rejected", "capped"})


@dataclass(frozen=True)
class AuditRecord:
    """One audited question.

    Attributes:
        request_id: The request id, shared with logs and traces.
        user_id: The authenticated user, or None for unauthenticated paths.
        database_id: The database the question targeted.
        session_id: The conversation session, if any.
        question: The user's text, as typed.
        sql: The SQL that was attempted, if any.
        outcome: One of `OUTCOMES`.
        error_category: The final error category, if the question failed.
        validation_rule: The validation rule that rejected SQL, if any.
        row_count: Rows returned to the user, if the query ran.
        tokens: Model tokens spent on this question.
        latency_ms: End-to-end time for the question.
    """

    request_id: str
    user_id: UUID | None
    database_id: str
    session_id: str | None
    question: str
    sql: str | None
    outcome: str
    error_category: str | None
    validation_rule: str | None
    row_count: int | None
    tokens: int
    latency_ms: float

    def __post_init__(self) -> None:
        if self.outcome not in OUTCOMES:
            raise ValueError(f"unknown audit outcome {self.outcome!r}")


def write_audit(connect: Connect, record: AuditRecord) -> None:
    """Insert one audit row and commit it.

    Auditing must never break a user's answer, so failures are logged by the
    caller and swallowed there, not raised here.
    """
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO query_audit (
                request_id, user_id, database_id, session_id, question, sql,
                outcome, error_category, validation_rule, row_count, tokens, latency_ms
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                record.request_id,
                record.user_id,
                record.database_id,
                record.session_id,
                record.question,
                record.sql,
                record.outcome,
                record.error_category,
                record.validation_rule,
                record.row_count,
                record.tokens,
                record.latency_ms,
            ),
        )
        conn.commit()


def recent_audit(connect: Connect, limit: int = 20) -> Iterator[dict[str, Any]]:
    """Yield the most recent audit rows, newest first.

    Args:
        connect: Auth database connection factory.
        limit: Maximum rows to return. Must be between 1 and 500.

    Raises:
        ValueError: If the limit is out of range.
    """
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    with connect() as conn:
        cursor = conn.execute(
            """
            SELECT created_at, request_id, user_id, database_id, outcome,
                   error_category, validation_rule, row_count, tokens,
                   latency_ms, question, sql
            FROM query_audit
            ORDER BY created_at DESC, id DESC
            LIMIT %s
            """,
            (limit,),
        )
        columns = [c.name for c in cursor.description or ()]
        for row in cursor.fetchall():
            yield dict(zip(columns, row, strict=True))
