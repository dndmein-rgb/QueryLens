"""Milestone D acceptance: cap blocks before any LLM call, and every question is audited."""

import datetime as dt
from contextlib import contextmanager

import fakeredis
from fastapi.testclient import TestClient

from querylens.api import create_app
from querylens.config import Settings
from querylens.llm import LLMResponse
from querylens.token_cap import DailyTokenCap
from tests.helpers import TEST_SECRET, auth_headers

UNUSED = "postgresql://unused"
NOW = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.UTC)


class CountingLLM:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system, user, metadata=None) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            text='{"sql": "DELETE FROM regions", "explanation": "x", "assumptions": []}',
            input_tokens=10,
            output_tokens=10,
        )


class FakeAudit:
    """Captures audit rows in memory instead of writing to Postgres."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def connect(self):
        raise AssertionError("connect should be patched in these tests")


def _client(llm, redis_client, cap: int, audit_rows: list, monkeypatch) -> TestClient:
    import querylens.api as api_module

    monkeypatch.setattr(
        api_module, "write_audit", lambda connect, record: audit_rows.append(record)
    )
    settings = Settings(
        readonly_dsn=UNUSED,
        databases={"sample": UNUSED},
        model="test",
        jwt_secret=TEST_SECRET,
        auth_dsn=UNUSED,
        daily_token_cap=cap,
    )
    app = create_app(
        settings,
        llm=llm,
        schema_loader=lambda: "regions\n  id int PK",
        auth_connect=lambda: _nullcontext(),
        redis_client=redis_client,
    )
    return TestClient(app)


@contextmanager
def _nullcontext():
    yield None


def test_cap_refuses_before_any_llm_call(monkeypatch) -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    DailyTokenCap(redis_client, cap=100).record(500)
    llm = CountingLLM()
    rows: list = []
    client = _client(llm, redis_client, cap=100, audit_rows=rows, monkeypatch=monkeypatch)

    body = client.post("/query", json={"question": "anything"}, headers=auth_headers()).json()

    assert llm.calls == 0
    assert body["error_category"] == "cap"
    assert rows[-1].outcome == "capped"


def test_every_rejected_question_writes_exactly_one_audit_row(monkeypatch) -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    rows: list = []
    client = _client(
        CountingLLM(), redis_client, cap=10_000, audit_rows=rows, monkeypatch=monkeypatch
    )

    client.post("/query", json={"question": "delete regions"}, headers=auth_headers())

    assert len(rows) == 1
    assert rows[0].outcome == "rejected"


def test_spend_is_recorded_and_counts_toward_the_cap(monkeypatch) -> None:
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    rows: list = []
    client = _client(
        CountingLLM(), redis_client, cap=10_000, audit_rows=rows, monkeypatch=monkeypatch
    )

    client.post("/query", json={"question": "delete regions"}, headers=auth_headers())

    # Three attempts (validation retries), 20 tokens each.
    assert DailyTokenCap(redis_client, cap=10_000).used() == 60
    assert rows[-1].tokens == 60


def test_audit_failure_does_not_break_the_answer(monkeypatch) -> None:
    import querylens.api as api_module

    def boom(connect, record):
        raise RuntimeError("database down")

    monkeypatch.setattr(api_module, "write_audit", boom)
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    settings = Settings(
        readonly_dsn=UNUSED,
        databases={"sample": UNUSED},
        model="test",
        jwt_secret=TEST_SECRET,
        auth_dsn=UNUSED,
    )
    app = create_app(
        settings,
        llm=CountingLLM(),
        schema_loader=lambda: "regions",
        auth_connect=lambda: _nullcontext(),
        redis_client=redis_client,
    )
    response = TestClient(app).post(
        "/query", json={"question": "delete regions"}, headers=auth_headers()
    )
    assert response.status_code == 200
