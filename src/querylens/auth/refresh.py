"""Refresh tokens: random opaque values, stored only as SHA-256 hashes.

Each refresh rotates the token. Presenting a token that was already rotated
means it was copied, so the whole family is revoked and the user must sign in
again. Lookup is by hash, so the plaintext never reaches the database.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg

REFRESH_TTL = dt.timedelta(days=14)


class InvalidRefresh(Exception):
    """The refresh token is unknown, expired, or was reused."""


@dataclass(frozen=True)
class IssuedRefresh:
    """A newly issued refresh token.

    Attributes:
        token: Plaintext. Give it to the client once. It is never stored.
        family_id: Groups every rotation of one login.
        expires_at: When the token stops being accepted.
    """

    token: str
    family_id: UUID
    expires_at: dt.datetime


@dataclass(frozen=True)
class Rotated:
    user_id: UUID
    issued: IssuedRefresh


def hash_token(token: str) -> str:
    """SHA-256 of the token. A 256-bit random value does not need a slow hash."""
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _insert(
    conn: psycopg.Connection[Any],
    user_id: UUID,
    family_id: UUID,
    now: dt.datetime,
) -> IssuedRefresh:
    token = secrets.token_urlsafe(32)
    expires_at = now + REFRESH_TTL
    conn.execute(
        "INSERT INTO refresh_tokens (user_id, family_id, token_hash, issued_at, expires_at) "
        "VALUES (%s, %s, %s, %s, %s)",
        (user_id, family_id, hash_token(token), now, expires_at),
    )
    return IssuedRefresh(token=token, family_id=family_id, expires_at=expires_at)


def issue_login(conn: psycopg.Connection[Any], user_id: UUID) -> IssuedRefresh:
    """Start a new token family for a fresh login."""
    return _insert(conn, user_id, uuid.uuid4(), _now())


def rotate(conn: psycopg.Connection[Any], presented: str) -> Rotated:
    """Exchange a refresh token for a new one.

    FOR UPDATE serializes concurrent refreshes with the same token. Only one
    can succeed, and the other sees the row as revoked, which triggers family
    revocation.

    Raises:
        InvalidRefresh: Unknown, expired, or reused. On reuse the family is
            revoked in this transaction, so the caller must commit even on error.
    """
    now = _now()
    presented_hash = hash_token(presented)
    row = conn.execute(
        "SELECT user_id, family_id, expires_at, revoked_at FROM refresh_tokens "
        "WHERE token_hash = %s FOR UPDATE",
        (presented_hash,),
    ).fetchone()
    if row is None:
        raise InvalidRefresh("invalid refresh token")

    user_id, family_id, expires_at, revoked_at = row
    if revoked_at is not None:
        conn.execute(
            "UPDATE refresh_tokens SET revoked_at = %s WHERE family_id = %s AND revoked_at IS NULL",
            (now, family_id),
        )
        raise InvalidRefresh("refresh token reuse detected")
    if expires_at <= now:
        raise InvalidRefresh("refresh token expired")

    conn.execute(
        "UPDATE refresh_tokens SET revoked_at = %s WHERE token_hash = %s",
        (now, presented_hash),
    )
    return Rotated(user_id=user_id, issued=_insert(conn, user_id, family_id, now))


def revoke_family_for(conn: psycopg.Connection[Any], presented: str) -> None:
    """Logout: revoke every live token in the family of a presented token.

    An unknown token is ignored, so logout always appears to succeed.
    """
    conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now() "
        "WHERE family_id = (SELECT family_id FROM refresh_tokens WHERE token_hash = %s) "
        "AND revoked_at IS NULL",
        (hash_token(presented),),
    )
