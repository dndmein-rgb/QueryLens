"""HTTP-level tests. No database is needed because the schema loader is stubbed."""

from fastapi.testclient import TestClient

from querylens.api import create_app
from querylens.config import Settings
from querylens.llm import ScriptedLLM
from querylens.pipeline.policy import RetryPolicy
from tests.helpers import TEST_SECRET, _no_db, auth_headers

STUB_SCHEMA = "regions\n  id int PK"


def _client(llm, fake_redis):
    settings = Settings(
        readonly_dsn="postgresql://unused",
        model="test-model",
        databases={"sample": "postgresql://unused"},
        jwt_secret=TEST_SECRET,
        auth_dsn="postgresql://unused",
        redis_url="redis://unused",
    )

    app = create_app(
        settings,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        auth_connect=_no_db,
        redis_client=fake_redis,
    )

    return TestClient(app)


def test_rejected_query_returns_200_with_error_category(fake_redis):
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    client = _client(ScriptedLLM([reply]), fake_redis)

    response = client.post(
        "/query",
        json={"question": "delete orders"},
        headers=auth_headers(),
    )
    body = response.json()

    assert response.status_code == 200
    assert body["error_category"] == "validation"
    assert body["rows"] == []


def test_unknown_database_is_404(fake_redis):
    client = _client(ScriptedLLM([]), fake_redis)

    response = client.post(
        "/query",
        json={"question": "hi", "database_id": "nope"},
        headers=auth_headers(),
    )

    assert response.status_code == 404


def test_empty_question_is_rejected_by_the_schema(fake_redis):
    client = _client(ScriptedLLM([]), fake_redis)

    # Validation runs before auth in FastAPI when the body fails the schema,
    # but send a token anyway so the test stays stable if dependency order changes.
    response = client.post(
        "/query",
        json={"question": ""},
        headers=auth_headers(),
    )

    assert response.status_code == 422


def test_response_always_carries_table_and_join_fields(fake_redis):
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    client = _client(ScriptedLLM([reply]), fake_redis)

    body = client.post(
        "/query",
        json={"question": "x"},
        headers=auth_headers(),
    ).json()

    assert body["tables"] == []
    assert body["joins"] == []
    assert body["uncertain_joins"] == []


def test_second_request_continues_the_same_session(fake_redis):
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    client = _client(ScriptedLLM([reply, reply]), fake_redis)
    headers = auth_headers()

    first = client.post("/query", json={"question": "x"}, headers=headers).json()
    second = client.post(
        "/query",
        json={
            "question": "y",
            "session_id": first["session_id"],
        },
        headers=headers,
    ).json()

    assert second["session_id"] == first["session_id"]


def test_session_id_with_unsafe_characters_is_rejected(fake_redis):
    client = _client(ScriptedLLM([]), fake_redis)

    response = client.post(
        "/query",
        json={"question": "x", "session_id": "../etc"},
        headers=auth_headers(),
    )

    assert response.status_code == 422


def test_response_reports_attempt_count(fake_redis):
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    client = _client(ScriptedLLM([reply]), fake_redis)

    body = client.post(
        "/query",
        json={"question": "x"},
        headers=auth_headers(),
    ).json()

    assert body["attempts"] == RetryPolicy().max_attempts
