import base64
import datetime as dt
import json
import uuid

import jwt
import pytest

from querylens.auth.tokens import (
    ACCESS_TTL,
    ALGORITHM,
    InvalidToken,
    issue_access_token,
    verify_access_token,
)


def _b64(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def test_alg_none_is_rejected() -> None:
    header = _b64({"alg": "none", "typ": "JWT"})
    payload = _b64({"sub": str(USER), "exp": 9999999999, "iat": 0, "jti": "j", "typ": "access"})
    forged = f"{header}.{payload}."
    with pytest.raises(InvalidToken):
        verify_access_token(forged, SECRET)


SECRET = "x" * 48
USER = uuid.uuid4()


def test_round_trip_returns_the_subject() -> None:
    token = issue_access_token(USER, SECRET)
    assert verify_access_token(token, SECRET).user_id == USER


def test_each_token_has_a_unique_jti() -> None:
    a = verify_access_token(issue_access_token(USER, SECRET), SECRET)
    b = verify_access_token(issue_access_token(USER, SECRET), SECRET)
    assert a.jti != b.jti


def test_expired_token_is_rejected() -> None:
    past = dt.datetime.now(dt.UTC) - ACCESS_TTL - dt.timedelta(minutes=1)
    token = issue_access_token(USER, SECRET, now=past)
    with pytest.raises(InvalidToken):
        verify_access_token(token, SECRET)


def test_wrong_secret_is_rejected() -> None:
    token = issue_access_token(USER, SECRET)
    with pytest.raises(InvalidToken):
        verify_access_token(token, "y" * 48)


def test_token_signed_with_another_algorithm_is_rejected() -> None:
    other = jwt.encode(
        {"sub": str(USER), "exp": 9999999999, "iat": 0, "jti": "j", "typ": "access"},
        "x" * 64,
        algorithm="HS512",
    )
    assert ALGORITHM == "HS256"
    with pytest.raises(InvalidToken):
        verify_access_token(other, SECRET)


def test_refresh_style_token_is_not_an_access_token() -> None:
    payload = {"sub": str(USER), "exp": 9999999999, "iat": 0, "jti": "j", "typ": "refresh"}
    token = jwt.encode(payload, SECRET, algorithm=ALGORITHM)
    with pytest.raises(InvalidToken):
        verify_access_token(token, SECRET)


def test_short_secret_is_refused_at_issue_time() -> None:
    with pytest.raises(ValueError):
        issue_access_token(USER, "too-short")
