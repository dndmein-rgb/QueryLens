"""Access tokens: short-lived HS256 JWTs with a unique id for revocation."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt

ALGORITHM = "HS256"
ACCESS_TTL = dt.timedelta(minutes=15)
MIN_SECRET_BYTES = 32


class InvalidToken(Exception):
    """The access token is malformed, expired, badly signed, or the wrong type."""


@dataclass(frozen=True)
class AccessClaims:
    """Verified claims from an access token.

    Attributes:
        user_id: The subject.
        jti: Unique token id, used for revocation.
        expires_at: When the token stops being valid. Sizes the denylist entry.
    """

    user_id: UUID
    jti: str
    expires_at: dt.datetime


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def check_secret(secret: str) -> None:
    """Refuse weak signing keys.

    Raises:
        ValueError: If the secret is shorter than `MIN_SECRET_BYTES`.
    """
    if len(secret.encode()) < MIN_SECRET_BYTES:
        raise ValueError(f"signing secret must be at least {MIN_SECRET_BYTES} bytes")


def issue_access_token(user_id: UUID, secret: str, now: dt.datetime | None = None) -> str:
    """Create a signed access token for a user.

    Args:
        user_id: The subject of the token.
        secret: The HMAC key.
        now: Override for the clock, for tests.

    Returns:
        The encoded JWT.
    """
    check_secret(secret)
    issued = now or _now()
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "iat": issued,
        "exp": issued + ACCESS_TTL,
        "jti": uuid.uuid4().hex,
        "typ": "access",
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def verify_access_token(token: str, secret: str) -> AccessClaims:
    """Decode and check an access token.

    The algorithm is pinned to HS256, which blocks `alg: none` and algorithm
    confusion. Signature, expiry, presence of every required claim, and the
    `typ` claim are all checked.

    Raises:
        InvalidToken: For any failure. The reason is never returned to clients.
    """
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp", "iat", "jti", "typ"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken("invalid access token") from exc

    if claims.get("typ") != "access":
        raise InvalidToken("invalid access token")
    try:
        user_id = UUID(str(claims["sub"]))
    except ValueError as exc:
        raise InvalidToken("invalid access token") from exc

    return AccessClaims(
        user_id=user_id,
        jti=str(claims["jti"]),
        expires_at=dt.datetime.fromtimestamp(claims["exp"], dt.UTC),
    )
