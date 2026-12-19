"""Tests for request ids, JSON logging, and tracing setup.

The API-level tests reuse the same fake-Redis and stub-LLM pattern as
tests/test_api.py, so they run offline.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from querylens.api import create_app
from querylens.config import Settings
from querylens.llm import ScriptedLLM
from querylens.observability import (
    REQUEST_ID_HEADER,
    JsonFormatter,
    bind_request_id,
    current_request_id,
    new_request_id,
)
from tests.helpers import TEST_SECRET, _no_db, auth_headers

UNUSED = "postgresql://unused"
DELETE_REPLY = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'


# --- Request id handling -----------------------------------------------------


def test_safe_incoming_id_is_kept() -> None:
    assert new_request_id("abc-DEF_123456") == "abc-DEF_123456"


def test_id_shorter_than_eight_characters_is_replaced() -> None:
    fresh = new_request_id("short")
    assert fresh != "short"
    assert len(fresh) == 32


def test_id_with_spaces_is_replaced() -> None:
    fresh = new_request_id("bad id with spaces!!")
    assert fresh != "bad id with spaces!!"


def test_id_longer_than_sixty_four_characters_is_replaced() -> None:
    too_long = "a" * 65
    assert new_request_id(too_long) != too_long


def test_missing_id_is_generated_as_hex_uuid() -> None:
    generated = new_request_id(None)
    assert len(generated) == 32
    int(generated, 16)  # raises if not hex


def test_generated_ids_are_unique() -> None:
    assert new_request_id() != new_request_id()


def test_request_id_is_bound_only_inside_block() -> None:
    assert current_request_id() is None
    with bind_request_id("req-123456789"):
        assert current_request_id() == "req-123456789"
    assert current_request_id() is None


def test_request_id_is_restored_after_nested_binding() -> None:
    with bind_request_id("outer-id-00001"):
        with bind_request_id("inner-id-00002"):
            assert current_request_id() == "inner-id-00002"
        assert current_request_id() == "outer-id-00001"


def test_request_id_is_cleared_even_when_block_raises() -> None:
    with pytest.raises(RuntimeError):
        with bind_request_id("boom-id-000001"):
            raise RuntimeError("fail")
    assert current_request_id() is None


# --- JSON formatter ----------------------------------------------------------


def _record(message: str = "hello") -> logging.LogRecord:
    return logging.LogRecord("querylens.test", logging.INFO, __file__, 1, message, None, None)


def test_formatter_emits_valid_json_with_core_fields() -> None:
    payload = json.loads(JsonFormatter().format(_record("hello")))
    assert payload["message"] == "hello"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "querylens.test"
    assert "ts" in payload


def test_formatter_includes_request_id_when_bound() -> None:
    with bind_request_id("req-abcdef12"):
        payload = json.loads(JsonFormatter().format(_record()))
    assert payload["request_id"] == "req-abcdef12"


def test_formatter_request_id_is_null_outside_a_request() -> None:
    payload = json.loads(JsonFormatter().format(_record()))
    assert payload["request_id"] is None


def test_formatter_includes_known_extra_fields() -> None:
    record = _record()
    record.stage = "generate"
    record.attempt = 2
    record.prompt_version = "2026-07-sql-v3"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["stage"] == "generate"
    assert payload["attempt"] == 2
    assert payload["prompt_version"] == "2026-07-sql-v3"


def test_formatter_ignores_unknown_extra_fields() -> None:
    record = _record()
    record.password = "should-not-appear"
    payload = json.loads(JsonFormatter().format(record))
    assert "password" not in payload


def test_formatter_skips_extra_fields_that_are_unset() -> None:
    payload = json.loads(JsonFormatter().format(_record()))
    assert "attempt" not in payload
    assert "stage" not in payload


def test_formatter_serializes_exception_info() -> None:
    try:
        raise ValueError("bad value")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "querylens.test", logging.ERROR, __file__, 1, "failed", None, sys.exc_info()
        )
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: bad value" in payload["exception"]


# --- Tracing -----------------------------------------------------------------


@pytest.fixture
def span_exporter() -> Iterator[InMemorySpanExporter]:
    """Capture spans in memory for assertions.

    OpenTelemetry allows the global provider to be set once per process. If
    another test already set it, reuse that provider and attach our exporter
    to it. Clear the exporter between tests so assertions see only their spans.
    """
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    yield exporter
    exporter.clear()


def test_tracer_records_named_span_with_attributes(span_exporter: InMemorySpanExporter) -> None:
    from querylens.observability import tracer

    with tracer().start_as_current_span("pipeline.validate") as span:
        span.set_attribute("validation.rule", "not_select")

    spans = span_exporter.get_finished_spans()
    assert [s.name for s in spans] == ["pipeline.validate"]
    assert spans[0].attributes["validation.rule"] == "not_select"


# --- API integration ---------------------------------------------------------


def _client(llm: ScriptedLLM, fake_redis) -> TestClient:
    settings = Settings(
        readonly_dsn=UNUSED,
        model="test-model",
        databases={"sample": UNUSED},
        jwt_secret=TEST_SECRET,
        auth_dsn=UNUSED,
        redis_url="redis://unused",
    )
    app = create_app(
        settings,
        llm=llm,
        schema_loader=lambda: "regions\n  id int PK",
        auth_connect=_no_db,
        redis_client=fake_redis,
    )
    return TestClient(app)


def test_response_echoes_a_safe_incoming_request_id(fake_redis) -> None:
    client = _client(ScriptedLLM([DELETE_REPLY]), fake_redis)
    response = client.post(
        "/query",
        json={"question": "x"},
        headers={**auth_headers(), REQUEST_ID_HEADER: "trace-test-0001"},
    )
    assert response.headers[REQUEST_ID_HEADER] == "trace-test-0001"


def test_response_replaces_an_unsafe_request_id(fake_redis) -> None:
    client = _client(ScriptedLLM([DELETE_REPLY]), fake_redis)
    response = client.post(
        "/query",
        json={"question": "x"},
        headers={**auth_headers(), REQUEST_ID_HEADER: "bad id!!"},
    )
    returned = response.headers[REQUEST_ID_HEADER]
    assert returned != "bad id!!"
    assert len(returned) == 32


def test_every_response_gets_a_request_id_even_without_auth(fake_redis) -> None:
    client = _client(ScriptedLLM([]), fake_redis)
    response = client.post("/query", json={"question": "x"})
    assert response.status_code == 401
    assert REQUEST_ID_HEADER in response.headers


def test_request_id_is_not_left_bound_after_request(fake_redis) -> None:
    client = _client(ScriptedLLM([DELETE_REPLY]), fake_redis)
    client.post(
        "/query",
        json={"question": "x"},
        headers={**auth_headers(), REQUEST_ID_HEADER: "leak-check-0001"},
    )
    assert current_request_id() is None


def test_api_query_emits_a_root_span(fake_redis, span_exporter: InMemorySpanExporter) -> None:
    client = _client(ScriptedLLM([DELETE_REPLY]), fake_redis)
    client.post("/query", json={"question": "x"}, headers=auth_headers())
    names = {s.name for s in span_exporter.get_finished_spans()}
    assert "api.query" in names
