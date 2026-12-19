"""Route tests for auth. Uses an in-memory user store so no database is needed."""

import uuid
from contextlib import contextmanager
from typing import Any

import fakeredis
import pytest
from fastapi.testclient import TestClient

from querylens.api import create_app
from querylens.auth.refresh import hash_token
from querylens.config import Settings
from querylens.llm import ScriptedLLM

SECRET = "s" * 48


class FakeConn:
    """Implements the handful of SQL statements the auth code issues."""

    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    def execute(self, sql: str, params: tuple = ()):
        s = " ".join(sql.split())
        st = self.state
        cur = _Result()
        if s.startswith("INSERT INTO users"):
            email, pw = params
            if any(u["email"] == email for u in st["users"].values()):
                from psycopg import errors as pg_errors

                raise pg_errors.UniqueViolation("dup")
            uid = uuid.uuid4()
            st["users"][uid] = {"id": uid, "email": email, "password_hash": pw}
            cur.row = (uid, email, pw)
        elif s.startswith("SELECT id, email, password_hash FROM users WHERE email"):
            u = next((u for u in st["users"].values() if u["email"] == params[0]), None)
            cur.row = None if u is None else (u["id"], u["email"], u["password_hash"])
        elif s.startswith("SELECT id, email, password_hash FROM users WHERE id"):
            u = st["users"].get(params[0])
            cur.row = None if u is None else (u["id"], u["email"], u["password_hash"])
        elif s.startswith("INSERT INTO refresh_tokens"):
            uid, fam, th, issued, exp = params
            st["refresh"][th] = {
                "user_id": uid,
                "family_id": fam,
                "expires_at": exp,
                "revoked_at": None,
            }
        elif s.startswith("SELECT user_id, family_id, expires_at, revoked_at"):
            r = st["refresh"].get(params[0])
            cur.row = (
                None
                if r is None
                else (
                    r["user_id"],
                    r["family_id"],
                    r["expires_at"],
                    r["revoked_at"],
                )
            )
        elif s.startswith("UPDATE refresh_tokens SET revoked_at = %s WHERE token_hash"):
            st["refresh"][params[1]]["revoked_at"] = params[0]
        elif s.startswith("UPDATE refresh_tokens SET revoked_at = %s WHERE family_id"):
            fam = params[1]
            for r in st["refresh"].values():
                if r["family_id"] == fam and r["revoked_at"] is None:
                    r["revoked_at"] = params[0]
        elif s.startswith("UPDATE refresh_tokens SET revoked_at = now() WHERE family_id"):
            th = params[0]
            fam = st["refresh"].get(th, {}).get("family_id")
            for r in st["refresh"].values():
                if fam is not None and r["family_id"] == fam and r["revoked_at"] is None:
                    r["revoked_at"] = "now"
        else:
            raise AssertionError(f"unexpected SQL: {s}")
        return cur

    def commit(self) -> None:
        pass


class _Result:
    def __init__(self) -> None:
        self.row: tuple[Any, ...] | None = None

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.row


@pytest.fixture
def state() -> dict[str, Any]:
    return {"users": {}, "refresh": {}}


@pytest.fixture
def client(state) -> TestClient:
    @contextmanager
    def connect():
        yield FakeConn(state)

    settings = Settings(
        readonly_dsn="postgresql://unused",
        model="test",
        databases={"sample": "postgresql://unused"},
        jwt_secret=SECRET,
        auth_dsn="postgresql://unused",
        redis_url="redis://unused",
        cookie_secure=False,
    )
    app = create_app(
        settings,
        llm=ScriptedLLM([]),
        schema_loader=lambda: "regions",
        auth_connect=connect,
        redis_client=fakeredis.FakeRedis(decode_responses=True),
    )
    return TestClient(app)


PASSWORD = "a long enough password"


def _register(client: TestClient, email: str = "user@example.com") -> None:
    response = client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text


def _login(client: TestClient, email: str = "user@example.com") -> dict:
    response = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()


def test_register_then_login_returns_access_token_and_cookie(client: TestClient) -> None:
    _register(client)
    response = client.post("/auth/login", json={"email": "user@example.com", "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["access_token"]
    set_cookie = response.headers["set-cookie"]
    assert "ql_refresh=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie.lower() or "samesite=strict" in set_cookie.lower()
    assert "Path=/auth/refresh" in set_cookie


def test_duplicate_registration_is_refused_without_revealing_the_email(client: TestClient) -> None:
    _register(client)
    response = client.post(
        "/auth/register", json={"email": "user@example.com", "password": PASSWORD}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "registration failed"


def test_wrong_password_and_unknown_email_look_identical(client: TestClient) -> None:
    _register(client)
    wrong = client.post(
        "/auth/login", json={"email": "user@example.com", "password": "nope nope nope"}
    )
    unknown = client.post(
        "/auth/login", json={"email": "ghost@example.com", "password": "nope nope nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_me_requires_a_valid_access_token(client: TestClient) -> None:
    assert client.get("/auth/me").status_code == 401
    _register(client)
    token = _login(client)["access_token"]
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


def test_query_requires_authentication(client: TestClient) -> None:
    response = client.post("/query", json={"question": "anything"})
    assert response.status_code == 401


def test_refresh_rotates_the_cookie(client: TestClient) -> None:
    _register(client)
    login = client.post("/auth/login", json={"email": "user@example.com", "password": PASSWORD})
    first = login.cookies.get("ql_refresh")
    assert first
    client.cookies.set("ql_refresh", first)
    response = client.post("/auth/refresh")
    assert response.status_code == 200
    assert response.cookies.get("ql_refresh") != first


def test_reusing_a_refresh_token_is_refused(client: TestClient) -> None:
    _register(client)

    login = client.post(
        "/auth/login",
        json={"email": "user@example.com", "password": PASSWORD},
    )

    first = login.cookies.get("ql_refresh")
    assert first is not None

    client.cookies.set("ql_refresh", first)
    client.post("/auth/refresh")

    client.cookies.set("ql_refresh", first)
    reused = client.post("/auth/refresh")

    assert reused.status_code == 401


def test_logout_revokes_the_access_token(client: TestClient) -> None:
    _register(client)
    tokens = _login(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_repeated_failures_lock_the_email(client: TestClient) -> None:
    _register(client)
    for _ in range(5):
        client.post(
            "/auth/login", json={"email": "user@example.com", "password": "wrong wrong wrong"}
        )
    locked = client.post("/auth/login", json={"email": "user@example.com", "password": PASSWORD})
    assert locked.status_code == 429


def test_refresh_token_is_stored_only_as_a_hash(client: TestClient, state) -> None:
    _register(client)
    login = client.post("/auth/login", json={"email": "user@example.com", "password": PASSWORD})
    plaintext = login.cookies.get("ql_refresh")
    assert plaintext is not None

    assert plaintext not in state["refresh"]
    assert hash_token(plaintext) in state["refresh"]
