"""HTTP-level tests. No database is needed because the schema loader is stubbed."""

from fastapi.testclient import TestClient

from querylens.api import create_app
from querylens.config import Settings
from querylens.llm import LLM, ScriptedLLM
from querylens.pipeline.policy import RetryPolicy

STUB_SCHEMA = "regions\n  id int PK"


def _client(llm: LLM) -> TestClient:
    settings = Settings(
        readonly_dsn="postgresql://unused",
        model="test-model",
        databases={"sample": "postgresql://unused"},
    )
    app = create_app(settings, llm=llm, schema_loader=lambda: STUB_SCHEMA)
    return TestClient(app)


def test_rejected_query_returns_200_with_error_category():
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    client = _client(ScriptedLLM([reply]))
    response = client.post("/query", json={"question": "delete orders"})
    body = response.json()
    assert response.status_code == 200
    assert body["error_category"] == "validation"
    assert body["rows"] == []


def test_unknown_database_is_404():
    client = _client(ScriptedLLM([]))
    response = client.post("/query", json={"question": "hi", "database_id": "nope"})
    assert response.status_code == 404


def test_empty_question_is_rejected_by_the_schema():
    client = _client(ScriptedLLM([]))
    response = client.post("/query", json={"question": ""})
    assert response.status_code == 422


def test_response_always_carries_table_and_join_fields():
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    body = _client(ScriptedLLM([reply])).post("/query", json={"question": "x"}).json()
    assert body["tables"] == []
    assert body["joins"] == []
    assert body["uncertain_joins"] == []


def test_second_request_continues_the_same_session():
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    client = _client(ScriptedLLM([reply, reply]))
    first = client.post("/query", json={"question": "x"}).json()
    second = client.post("/query", json={"question": "y", "session_id": first["session_id"]}).json()
    assert second["session_id"] == first["session_id"]


def test_session_id_with_unsafe_characters_is_rejected():
    client = _client(ScriptedLLM([]))
    response = client.post("/query", json={"question": "x", "session_id": "../etc"})
    assert response.status_code == 422


def test_response_reports_attempt_count():
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    body = _client(ScriptedLLM([reply])).post("/query", json={"question": "x"}).json()
    assert body["attempts"] == RetryPolicy().max_attempts
