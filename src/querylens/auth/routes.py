"""Auth endpoints: register, login, refresh, logout, and me.

Failures never reveal whether an email is registered. Login verifies a hash
even when the email is unknown, so response time does not reveal accounts.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field

from querylens.auth.cookies import REFRESH_COOKIE, REFRESH_PATH, CookieSettings
from querylens.auth.denylist import Denylist
from querylens.auth.dependencies import AuthContext
from querylens.auth.passwords import WeakPassword, hash_password, verify_password
from querylens.auth.ratelimit import LoginLimiter
from querylens.auth.refresh import (
    REFRESH_TTL,
    InvalidRefresh,
    issue_login,
    revoke_family_for,
    rotate,
)
from querylens.auth.tokens import ACCESS_TTL, issue_access_token
from querylens.auth.users import EmailTaken, create_user, find_user_by_email, find_user_by_id

logger = logging.getLogger(__name__)
# A real Argon2 hash verified when the email is unknown, so timing does not reveal accounts.
_DUMMY_HASH = hash_password("timing-equalizer-value")

Connect = Callable[[], AbstractContextManager[psycopg.Connection[Any]]]


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class RegisteredOut(BaseModel):
    user_id: str


class MeOut(BaseModel):
    user_id: str
    email: str


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def build_router(
    *,
    connect: Connect,
    secret: str,
    denylist: Denylist,
    limiter: LoginLimiter,
    current_user: Callable[[Request], AuthContext],
    cookies: CookieSettings,
) -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["auth"])

    def set_refresh_cookie(response: Response, token: str) -> None:
        response.set_cookie(
            key=REFRESH_COOKIE,
            value=token,
            max_age=int(REFRESH_TTL.total_seconds()),
            path=REFRESH_PATH,
            httponly=True,
            secure=cookies.secure,
            samesite="strict",
        )

    def clear_refresh_cookie(response: Response) -> None:
        response.delete_cookie(
            key=REFRESH_COOKIE,
            path=REFRESH_PATH,
            httponly=True,
            secure=cookies.secure,
            samesite="strict",
        )

    @router.post("/register", status_code=status.HTTP_201_CREATED, response_model=RegisteredOut)
    def register(body: RegisterIn) -> RegisteredOut:
        try:
            password_hash = hash_password(body.password)
        except WeakPassword as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        with connect() as conn:
            try:
                user = create_user(conn, str(body.email).lower(), password_hash)
            except EmailTaken as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="registration failed",
                ) from exc
            conn.commit()
        return RegisteredOut(user_id=str(user.id))

    @router.post("/login", response_model=TokenOut)
    def login(body: LoginIn, request: Request, response: Response) -> TokenOut:
        email = str(body.email).lower()
        ip = _client_ip(request)

        logger.info("Login attempt started")

        try:
            if limiter.is_locked(email, ip):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="too many failed attempts; try again later",
                )

            logger.info("Login limiter check passed")

            with connect() as conn:
                logger.info("AUTH database connection established")

                user = find_user_by_email(conn, email)
                logger.info("User lookup completed; found=%s", user is not None)

                ok = verify_password(
                    user.password_hash if user else _DUMMY_HASH,
                    body.password,
                )
                logger.info("Password verification completed")

                if user is None or not ok:
                    limiter.record_failure(email, ip)
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="invalid email or password",
                    )

                issued = issue_login(conn, user.id)
                logger.info("Refresh-token creation completed")

                conn.commit()
                logger.info("Login transaction committed")

            limiter.reset_email(email)

            access_token = issue_access_token(user.id, secret)
            logger.info("Access token generated")

            set_refresh_cookie(response, issued.token)

            return TokenOut(
                access_token=access_token,
                expires_in=int(ACCESS_TTL.total_seconds()),
            )

        except HTTPException:
            raise
        except Exception:
            logger.exception("Unhandled exception during login")
            raise

    @router.post("/refresh", response_model=TokenOut)
    def refresh(
        response: Response,
        refresh_cookie: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
    ) -> TokenOut:
        if not refresh_cookie:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated"
            )
        with connect() as conn:
            try:
                rotated = rotate(conn, refresh_cookie)
            except InvalidRefresh as exc:
                # Commit first: a reuse detection must persist the family revocation.
                conn.commit()
                clear_refresh_cookie(response)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="not authenticated",
                ) from exc
            conn.commit()
        set_refresh_cookie(response, rotated.issued.token)
        return TokenOut(
            access_token=issue_access_token(rotated.user_id, secret),
            expires_in=int(ACCESS_TTL.total_seconds()),
        )

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
    def logout(
        request: Request,
        response: Response,
        refresh_cookie: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
    ) -> Response:
        auth = current_user(request)
        denylist.revoke(auth.jti, auth.expires_at)
        if refresh_cookie:
            with connect() as conn:
                revoke_family_for(conn, refresh_cookie)
                conn.commit()
        clear_refresh_cookie(response)
        response.status_code = status.HTTP_204_NO_CONTENT
        return response

    @router.get("/me", response_model=MeOut)
    def me(request: Request) -> MeOut:
        auth = current_user(request)
        with connect() as conn:
            user = find_user_by_id(conn, auth.user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated"
            )
        return MeOut(user_id=str(user.id), email=user.email)

    return router
