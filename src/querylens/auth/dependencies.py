"""FastAPI dependency: bearer token in, authenticated user out."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, Request, status

from querylens.auth.denylist import Denylist
from querylens.auth.tokens import InvalidToken, verify_access_token


@dataclass(frozen=True)
class AuthContext:
    """The authenticated caller.

    Attributes:
        user_id: The verified subject.
        jti: The access token id, for revocation.
        expires_at: The token's expiry, for sizing the denylist entry.
    """

    user_id: UUID
    jti: str
    expires_at: dt.datetime


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer_token(request: Request) -> str | None:
    """Return the token from an ``Authorization: Bearer`` header, or None."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def make_current_user(secret: str, denylist: Denylist) -> Callable[[Request], AuthContext]:
    """Build the dependency with its secret and denylist injected.

    The token is read from the request inside the function, so no
    ``Depends(...)`` call appears in an argument default.
    """

    def current_user(request: Request) -> AuthContext:
        token = _bearer_token(request)
        if token is None:
            raise unauthorized()
        try:
            claims = verify_access_token(token, secret)
        except InvalidToken as exc:
            raise unauthorized() from exc
        if denylist.is_revoked(claims.jti):
            raise unauthorized()
        return AuthContext(user_id=claims.user_id, jti=claims.jti, expires_at=claims.expires_at)

    return current_user
