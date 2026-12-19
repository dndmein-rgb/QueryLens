"""Telemetry tests: request id on spans, structured stage events, and answer logging.

All offline. The LLM is scripted and the DSN is unreachable, so the failure
paths are exercised without a database.
"""

from __future__ import annotations

import json
import logging
from datetime import date

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from querylens.app import make_graph
from querylens.llm import ScriptedLLM
from querylens.observability import (
    JsonFormatter,
    RequestIdSpanProcessor,
    bind_request_id,
    log_event,
)
from querylens.pipeline.graph import answer

STUB_SCHEMA = "regions\n  id int PK"
UNUSED = "postgresql://unused"
TODAY = date(2026, 7, 1)
DELETE_REPLY = '{"sql": "DELETE FROM regions", "explanation": "x", "assumptions": []}'


def _provider_with_exporter() -> tuple[TracerProvider, InMemorySpanExporter]:
    """A private provider, so tests never depend on the process-global one."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(RequestIdSpanProcessor())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


def test_span_started_inside_a_request_carries_its_id() -> None:
    provider, exporter = _provider_with_exporter()
    tracer = provider.get_tracer("test")
    with bind_request_id("req-span-0001"):
        with tracer.start_as_current_span("inside"):
            pass
    with tracer.start_as_current_span("outside"):
        pass

    by_name = {s.name: s for s in exporter.get_finished_spans()}
    assert by_name["inside"].attributes["request.id"] == "req-span-0001"
    assert "request.id" not in (by_name["outside"].attributes or {})


def test_log_event_keeps_known_fields_and_drops_unknown_ones() -> None:
    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("querylens.test.telemetry")
    logger.addHandler(Capture())
    logger.setLevel(logging.INFO)
    try:
        log_event(
            logger,
            "validation rejected",
            stage="validate",
            outcome="rejected",
            rule="not_select",
            password="must-not-appear",
        )
    finally:
        logger.handlers.clear()

    payload = json.loads(JsonFormatter().format(records[0]))
    assert payload["stage"] == "validate"
    assert payload["rule"] == "not_select"
    assert "password" not in payload


def test_rejected_query_emits_a_validate_event_with_the_rule(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = make_graph(
        dsn=UNUSED,
        llm=ScriptedLLM([DELETE_REPLY]),
        schema_loader=lambda: STUB_SCHEMA,
    )
    with caplog.at_level(logging.INFO, logger="querylens"):
        result = answer(graph, "delete regions", TODAY)

    assert result.error_category == "validation"

    rejected = [r for r in caplog.records if getattr(r, "stage", None) == "validate"]

    assert rejected
    assert getattr(rejected[0], "outcome", None) == "rejected"
    assert getattr(rejected[0], "rule", None) == "not_select"


def test_answer_emits_one_summary_event_with_timing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = make_graph(
        dsn=UNUSED,
        llm=ScriptedLLM([DELETE_REPLY]),
        schema_loader=lambda: STUB_SCHEMA,
    )
    with caplog.at_level(logging.INFO, logger="querylens"):
        answer(graph, "delete regions", TODAY)

    summaries = [r for r in caplog.records if getattr(r, "stage", None) == "answer"]

    assert len(summaries) == 1
    assert getattr(summaries[0], "outcome", None) == "error"
    assert getattr(summaries[0], "latency_ms", -1) >= 0


def test_generate_metadata_carries_request_id_placeholder_outside_a_request() -> None:
    """Outside a request the LangSmith metadata uses the NO_REQUEST sentinel, not None."""
    seen: list[dict] = []

    class Spy(ScriptedLLM):
        def complete(self, system, user, metadata=None):
            seen.append(dict(metadata or {}))
            return super().complete(system, user, metadata)

    graph = make_graph(
        dsn=UNUSED,
        llm=Spy([DELETE_REPLY]),
        schema_loader=lambda: STUB_SCHEMA,
    )
    answer(graph, "delete regions", TODAY)
    assert seen[0]["request_id"] == "none"
    assert seen[0]["prompt_version"]
