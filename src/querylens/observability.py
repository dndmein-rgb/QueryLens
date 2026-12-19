"""Request ids, structured logs, and OpenTelemetry setup.

Everything that needs a request id reads it from `current_request_id()`, so
the id travels from the HTTP layer into logs, spans, and LangSmith metadata
without being passed through every function signature.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)

REQUEST_ID_HEADER = "X-Request-ID"
PROMPT_VERSION = "2026-07-sql-v3"
SERVICE_NAME = "querylens"
NO_REQUEST = "none"

#: Accept only short, safe ids from callers. Anything else is replaced.
_VALID_INCOMING_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

_request_id: ContextVar[str | None] = ContextVar("querylens_request_id", default=None)

#: Fields a log record may carry. Anything else passed via `extra` is dropped,
#: so an accidental `password=` or a large object never reaches the log.
_LOG_FIELDS = (
    "request_id",
    "prompt_version",
    "stage",
    "attempt",
    "category",
    "outcome",
    "rule",
    "tables",
    "sql",
    "rows",
    "truncated",
    "elapsed_ms",
    "estimated_cost",
    "tokens",
    "latency_ms",
    "attempts",
    "error_category",
    "chart_skipped",
)


def new_request_id(incoming: str | None = None) -> str:
    """Return the caller's id when it is safe to use, otherwise a fresh one."""
    if incoming and _VALID_INCOMING_ID.match(incoming):
        return incoming
    return uuid.uuid4().hex


def current_request_id() -> str | None:
    """The request id bound to the current context, or None outside a request."""
    return _request_id.get()


@contextmanager
def bind_request_id(request_id: str) -> Iterator[None]:
    """Attach a request id to the current context for the duration of the block."""
    token = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(token)


class JsonFormatter(logging.Formatter):
    """Render each record as one JSON object per line.

    Adds the request id and any known context field passed via `extra`.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": current_request_id(),
        }
        for name in _LOG_FIELDS:
            if name == "request_id":
                continue
            value = getattr(record, name, None)
            if value is not None:
                payload[name] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def log_event(
    logger: logging.Logger,
    message: str,
    *,
    stage: str,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit one structured event for a pipeline stage.

    Only names in `_LOG_FIELDS` are kept. Callers pass what they know, and the
    formatter writes it next to the request id.
    """
    safe = {k: v for k, v in fields.items() if k in _LOG_FIELDS}
    logger.log(level, message, extra={"stage": stage, **safe})


_configured = False


def configure_logging(level: str | None = None) -> None:
    """Install the JSON handler on the root logger once. Safe to call repeatedly."""
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(level or os.environ.get("QUERYLENS_LOG_LEVEL", "INFO").upper())
    _configured = True


class RequestIdSpanProcessor(SpanProcessor):
    """Stamps the current request id on every span when the span starts.

    Spans created on worker threads inside a request still get the id, because
    the id travels in a context variable. A span with no request in scope gets
    no attribute.
    """

    def on_start(self, span: Span, parent_context: Any | None = None) -> None:
        request_id = current_request_id()
        if request_id:
            span.set_attribute("request.id", request_id)

    def on_end(self, span: ReadableSpan) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True


_tracing_configured = False


def langsmith_enabled() -> bool:
    """True when LangSmith tracing is switched on and a key is present.

    The key itself is never read into logs or returned.
    """
    flag = os.environ.get("LANGSMITH_TRACING", "").strip().lower()
    return flag in {"1", "true", "yes"} and bool(os.environ.get("LANGSMITH_API_KEY"))


def configure_tracing(service_name: str = SERVICE_NAME) -> TracerProvider:
    """Set up the global tracer provider once per process.

    Exports to an OTLP/HTTP endpoint when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set,
    otherwise to the console when ``QUERYLENS_TRACE_CONSOLE=1``. Repeated calls
    return the existing provider.
    """
    global _tracing_configured
    existing = trace.get_tracer_provider()
    if _tracing_configured and isinstance(existing, TracerProvider):
        return existing

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(RequestIdSpanProcessor())

    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
        provider.add_span_processor(BatchSpanProcessor(exporter))
    elif os.environ.get("QUERYLENS_TRACE_CONSOLE", "0") == "1":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    _tracing_configured = True
    if not isinstance(existing, TracerProvider):
        trace.set_tracer_provider(provider)
        logging.getLogger(__name__).info(
            "tracing configured",
            extra={"stage": "startup"},
        )
        return provider
    # A provider was set by someone else (for example a test). Use it.
    return existing


def tracer() -> trace.Tracer:
    """The tracer for all QueryLens spans."""
    return trace.get_tracer(SERVICE_NAME)
