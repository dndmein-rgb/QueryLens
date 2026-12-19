"""User storage. Every query takes bound parameters only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
from psycopg import errors as pg_errors


class EmailTaken(Exception):
    """A user with this email already exists."""


@dataclass(frozen=True)
class User:
    id: UUID
    email: str
    password_hash: str


def _row_to_user(row: tuple[Any, ...]) -> User:
    return User(id=row[0], email=row[1], password_hash=row[2])


def create_user(conn: psycopg.Connection[Any], email: str, password_hash: str) -> User:
    """Insert a user.

    Raises:
        EmailTaken: If the email is already registered.
    """
    try:
        row = conn.execute(
            "INSERT INTO users (email, password_hash) VALUES (%s, %s) "
            "RETURNING id, email, password_hash",
            (email, password_hash),
        ).fetchone()
    except pg_errors.UniqueViolation as exc:
        raise EmailTaken(email) from exc
    if row is None:
        raise RuntimeError("insert returned no row")
    return _row_to_user(row)


def find_user_by_email(conn: psycopg.Connection[Any], email: str) -> User | None:
    row = conn.execute(
        "SELECT id, email, password_hash FROM users WHERE email = %s",
        (email,),
    ).fetchone()
    return None if row is None else _row_to_user(row)


def find_user_by_id(conn: psycopg.Connection[Any], user_id: UUID) -> User | None:
    row = conn.execute(
        "SELECT id, email, password_hash FROM users WHERE id = %s",
        (user_id,),
    ).fetchone()
    return None if row is None else _row_to_user(row)
