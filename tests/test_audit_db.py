"""The audit table is append-only for the application role, enforced by the database."""

import os
import uuid

import psycopg
import pytest

from querylens.audit import AuditRecord, write_audit


@pytest.fixture
def auth_conn():
    dsn = os.environ["QUERYLENS_AUTH_APP_DSN"]
    with psycopg.connect(dsn) as conn:
        yield conn


def _record() -> AuditRecord:
    return AuditRecord(
        request_id=uuid.uuid4().hex,
        user_id=None,
        database_id="sample",
        session_id=None,
        question="test question",
        sql=None,
        outcome="answered",
        error_category=None,
        validation_rule=None,
        row_count=1,
        tokens=5,
        latency_ms=1.0,
    )


def test_application_can_insert_audit_rows(auth_dsn) -> None:
    from contextlib import contextmanager

    @contextmanager
    def connect():
        with psycopg.connect(auth_dsn) as conn:
            yield conn

    write_audit(connect, _record())


def test_update_on_audit_rows_is_refused(auth_conn) -> None:
    auth_conn.execute(
        "INSERT INTO query_audit (request_id, database_id, question, outcome) "
        "VALUES ('tamper-test-0001', 'sample', 'q', 'answered')"
    )
    auth_conn.commit()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        auth_conn.execute(
            "UPDATE query_audit SET outcome = 'answered' WHERE request_id = 'tamper-test-0001'"
        )
    auth_conn.rollback()


def test_delete_on_audit_rows_is_refused(auth_conn) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        auth_conn.execute("DELETE FROM query_audit WHERE request_id = 'nonexistent'")
    auth_conn.rollback()
