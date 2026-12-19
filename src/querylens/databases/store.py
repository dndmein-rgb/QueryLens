"""CRUD for registered_databases."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

import psycopg

from querylens.auth.crypto import decrypt_secret, encrypt_secret
from querylens.databases.models import RegisteredDatabase


class DatabaseConflict(Exception):
    """Id already taken."""


class DatabaseNotFound(Exception):
    """No row for this id owned by this user."""


def _from_tuple(row: tuple[object, ...]) -> RegisteredDatabase:
    return RegisteredDatabase(
        id=str(row[0]),
        user_id=row[1] if isinstance(row[1], UUID) else UUID(str(row[1])),
        display_name=str(row[2]),
        host=str(row[3]),
        port=int(row[4]),  # type: ignore[arg-type]
        dbname=str(row[5]),
        username=str(row[6]),
        password_enc=str(row[7]),
        sslmode=str(row[8]),
        created_at=row[9] if isinstance(row[9], datetime) else datetime.fromisoformat(str(row[9])),
    )


def list_for_user(conn: psycopg.Connection, user_id: UUID) -> list[RegisteredDatabase]:
    rows = conn.execute(
        """
        SELECT id, user_id, display_name, host, port, dbname, username,
               password_enc, sslmode, created_at
        FROM registered_databases
        WHERE user_id = %s
        ORDER BY created_at
        """,
        (user_id,),
    ).fetchall()
    return [_from_tuple(tuple(r)) for r in rows]


def get_for_user(conn: psycopg.Connection, user_id: UUID, database_id: str) -> RegisteredDatabase:
    row = conn.execute(
        """
        SELECT id, user_id, display_name, host, port, dbname, username,
               password_enc, sslmode, created_at
        FROM registered_databases
        WHERE id = %s AND user_id = %s
        """,
        (database_id, user_id),
    ).fetchone()
    if row is None:
        raise DatabaseNotFound(database_id)
    return _from_tuple(tuple(row))


def create(
    conn: psycopg.Connection,
    *,
    user_id: UUID,
    database_id: str,
    display_name: str,
    host: str,
    port: int,
    dbname: str,
    username: str,
    password: str,
    sslmode: str,
    encryption_key: str,
) -> RegisteredDatabase:
    password_enc = encrypt_secret(password, encryption_key)
    try:
        row = conn.execute(
            """
            INSERT INTO registered_databases (
                id, user_id, display_name, host, port, dbname,
                username, password_enc, sslmode
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, user_id, display_name, host, port, dbname, username,
                      password_enc, sslmode, created_at
            """,
            (
                database_id,
                user_id,
                display_name,
                host,
                port,
                dbname,
                username,
                password_enc,
                sslmode,
            ),
        ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise DatabaseConflict(database_id) from exc
    assert row is not None
    return _from_tuple(tuple(row))


def delete_for_user(conn: psycopg.Connection, user_id: UUID, database_id: str) -> None:
    cur = conn.execute(
        "DELETE FROM registered_databases WHERE id = %s AND user_id = %s",
        (database_id, user_id),
    )
    if cur.rowcount == 0:
        raise DatabaseNotFound(database_id)


def resolve_dsn(
    conn: psycopg.Connection,
    user_id: UUID,
    database_id: str,
    encryption_key: str,
) -> str:
    record = get_for_user(conn, user_id, database_id)
    password = decrypt_secret(record.password_enc, encryption_key)
    return record.dsn(password)
