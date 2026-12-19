"""Request ids, structured logs, and OpenTelemetry setup.

Everything that needs a request id reads it from `current_request_id()`, so
the id travels from the HTTP layer into logs, spans, and the audit record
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
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)

REQUEST_ID_HEADER = "X-Request-ID"
PROMPT_VERSION = "2026-07-sql-v3"
SERVICE_NAME = "querylens"

#: Accept only short, safe ids from callers. Anything else is replaced.
_VALID_INCOMING_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

_request_id: ContextVar[str | None] = ContextVar("querylens_request_id", default=None)

_LOG_FIELDS = ("request_id", "prompt_version", "stage", "attempt", "category")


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

    Adds the request id and any of the known context fields passed via `extra`.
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
            value = getattr(record, name, None)
            if value is not None and name != "request_id":
                payload[name] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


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


_tracing_configured = False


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
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")

    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
        provider.add_span_processor(BatchSpanProcessor(exporter))
    elif os.environ.get("QUERYLENS_TRACE_CONSOLE", "0") == "1":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    if not isinstance(existing, TracerProvider):
        trace.set_tracer_provider(provider)
        _tracing_configured = True
        return provider
    # A provider was set by someone else (for example a test). Use it.
    _tracing_configured = True
    return existing


def tracer() -> trace.Tracer:
    """The tracer for all QueryLens spans."""
    return trace.get_tracer(SERVICE_NAME)
