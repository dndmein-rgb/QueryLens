"""HTTP API: ``POST /query`` answers a question and keeps a conversation.
``POST /export.csv`` streams a validated query as CSV.

Run it with::

    uv run uvicorn querylens.api:create_app --factory --reload

Analysis questions (comparisons and anomaly scans) are routed before the SQL
pipeline, unless the session is waiting for a clarification reply.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from querylens.analysis.intent import Intent, detect_intent
from querylens.analysis.service import AnalysisReport, run_analysis
from querylens.app import make_cache, make_graph
from querylens.chat import make_session_store
from querylens.config import Settings, load_settings
from querylens.export import ExportRefused, stream_csv
from querylens.llm import LLM, build_llm
from querylens.pipeline.conversation import Conversation
from querylens.pipeline.explain import JoinCheck
from querylens.pipeline.graph import Answer, PipelineGraph
from querylens.pipeline.session import SessionStore
from querylens.safety.errors import ExecutionError, ValidationError
from querylens.schema.introspect import introspect
from querylens.schema.models import Schema

# Session ids become Redis keys, so only URL-safe characters are accepted.
SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class QueryRequest(BaseModel):
    """Body of ``POST /query``.

    Attributes:
        question: The message. For a pending clarification it is the user's answer.
        database_id: A key from `Settings.databases`.
        session_id: Omit to start a new conversation. Send the returned id to continue.
    """

    question: str = Field(min_length=1, max_length=500)
    database_id: str = Field(default="sample", max_length=64)
    session_id: str | None = Field(default=None, pattern=SESSION_ID_PATTERN)


class ExportRequest(BaseModel):
    """Body of ``POST /export.csv``.

    Attributes:
        sql: The SQL to run. It goes through the same validator as /query.
        database_id: A key from `Settings.databases`.
    """

    sql: str = Field(min_length=1, max_length=5000)
    database_id: str = Field(default="sample", max_length=64)


class JoinOut(BaseModel):
    """One join check, as returned to clients."""

    left: str
    right: str
    confidence: str
    reason: str


class AnalysisOut(BaseModel):
    """Analysis-specific fields, present only for comparison and anomaly answers.

    Attributes:
        kind: ``compare`` or ``anomaly``.
        grounded: True when the summary's figures were verified.
        totals: Headline figures for comparisons.
        anomalies: Flagged months for scans.
    """

    kind: str
    grounded: bool
    summary_source: str
    totals: dict[str, Any] | None = None
    anomalies: list[dict[str, Any]] = Field(default_factory=list)


class QueryResponse(BaseModel):
    """Body returned by ``POST /query``.

    Money values arrive as strings because Pydantic serializes `Decimal` that way.
    Floats would introduce rounding error in the response.
    """

    session_id: str
    sql: str | None
    explanation: str
    assumptions: list[str]
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    error: str | None
    error_category: str | None
    clarification: str | None = None
    clarification_options: list[str] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    joins: list[JoinOut] = Field(default_factory=list)
    uncertain_joins: list[JoinOut] = Field(default_factory=list)
    tokens: int
    latency_ms: float
    attempts: int = 1
    analysis: AnalysisOut | None = None


def _join_out(check: JoinCheck) -> JoinOut:
    return JoinOut(
        left=check.left,
        right=check.right,
        confidence=check.confidence,
        reason=check.reason,
    )


def _answer_response(session_id: str, result: Answer) -> QueryResponse:
    return QueryResponse(
        session_id=session_id,
        sql=result.sql,
        explanation=result.explanation,
        assumptions=list(result.assumptions),
        columns=list(result.columns),
        rows=[list(row) for row in result.rows],
        truncated=result.truncated,
        error=result.error,
        error_category=result.error_category,
        clarification=result.clarification_question,
        clarification_options=list(result.clarification_options),
        tables=list(result.tables),
        joins=[_join_out(j) for j in result.joins],
        uncertain_joins=[_join_out(j) for j in result.uncertain_joins],
        tokens=result.tokens,
        latency_ms=result.latency_ms,
        attempts=result.attempts,
    )


def _analysis_response(session_id: str, report: AnalysisReport) -> QueryResponse:
    return QueryResponse(
        session_id=session_id,
        sql=report.sql,
        explanation=report.summary,
        assumptions=list(report.assumptions),
        columns=list(report.columns),
        rows=[list(row) for row in report.rows],
        truncated=False,
        error=None,
        error_category=None,
        tables=list(report.tables),
        joins=[_join_out(j) for j in report.joins],
        uncertain_joins=[_join_out(j) for j in report.joins if j.confidence == "uncertain"],
        tokens=0,
        latency_ms=0.0,
        analysis=AnalysisOut(
            kind=report.kind,
            grounded=report.grounded,
            summary_source=report.summary_source,
            totals=report.totals,
            anomalies=[dict(a) for a in report.anomalies],
        ),
    )


def _error_response(session_id: str, message: str, category: str) -> QueryResponse:
    return QueryResponse(
        session_id=session_id,
        sql=None,
        explanation="",
        assumptions=[],
        columns=[],
        rows=[],
        truncated=False,
        error=message,
        error_category=category,
        tokens=0,
        latency_ms=0.0,
    )


def create_app(
    settings: Settings | None = None,
    llm: LLM | None = None,
    schema_loader: Callable[[], str] | None = None,
) -> FastAPI:
    """Build the FastAPI application.

    Args:
        settings: Runtime settings. Defaults to `load_settings()`.
        llm: The model interface. Defaults to the configured provider.
        schema_loader: Optional schema override, used in tests.

    Returns:
        A configured FastAPI app.
    """
    cfg = settings or load_settings()
    model: LLM = llm or build_llm(cfg.provider, cfg.model)
    prose: LLM = llm or build_llm(cfg.provider, cfg.model, json_mode=False)
    sessions: SessionStore = make_session_store(cfg.redis_url)

    graphs: dict[str, PipelineGraph] = {}
    lock = threading.Lock()

    def graph_for(database_id: str, dsn: str) -> PipelineGraph:
        """Return the pipeline for a database, building it on first use."""
        with lock:
            graph = graphs.get(database_id)
            if graph is None:
                graph = make_graph(
                    dsn=dsn,
                    llm=model,
                    policy=cfg.policy,
                    sample_allowlist=cfg.sample_allowlist,
                    schema_loader=schema_loader,
                    cache=make_cache(cfg.redis_url, database_id),
                )
                graphs[database_id] = graph
            return graph

    def run_analysis_turn(
        conversation: Conversation,
        question: str,
        intent: Intent,
        dsn: str,
    ) -> QueryResponse:
        """Run an analysis question and record it as a turn, so follow-ups can build on it."""
        structure: Schema | None
        try:
            structure = introspect(dsn, sample_allowlist=cfg.sample_allowlist)
        except Exception:
            structure = None
        try:
            report = run_analysis(intent, dsn, cfg, prose, date.today(), structure)
        except ExecutionError as exc:
            return _error_response(conversation.session_id, exc.message, exc.category)
        except ValidationError as exc:
            return _error_response(conversation.session_id, exc.message, "validation")
        conversation.record_turn(
            question,
            report.sql,
            report.summary,
            report.columns,
            len(report.rows),
        )
        return _analysis_response(conversation.session_id, report)

    app = FastAPI(title="QueryLens", version="0.4.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.post("/query", response_model=QueryResponse)
    def query(req: QueryRequest) -> QueryResponse:
        """Answer a message in a session. Failures come back in the body with a category."""
        dsn = cfg.databases.get(req.database_id)
        if dsn is None:
            raise HTTPException(
                status_code=404,
                detail=f"unknown database_id {req.database_id!r}",
            )

        conversation = Conversation(graph_for(req.database_id, dsn), sessions, req.session_id)

        # A pending clarification always takes the reply, even if it looks like analysis.
        if conversation.pending is None:
            intent = detect_intent(req.question)
            if intent.kind != "none":
                return run_analysis_turn(conversation, req.question, intent, dsn)

        try:
            result = conversation.ask(req.question)
        except ValueError as exc:
            # Whitespace-only input passes min_length but is rejected by Conversation.
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _answer_response(conversation.session_id, result)

    @app.post("/export.csv")
    def export_csv(req: ExportRequest) -> StreamingResponse:
        """Stream a validated query as CSV.

        Rejected SQL returns 422 before any bytes are sent. The first chunk is
        pulled eagerly so validation and connection errors surface as HTTP
        errors, not as a broken stream after headers are out.
        """
        dsn = cfg.databases.get(req.database_id)
        if dsn is None:
            raise HTTPException(
                status_code=404,
                detail=f"unknown database_id {req.database_id!r}",
            )

        chunks = stream_csv(dsn, req.sql, cfg.policy)
        try:
            first = next(chunks)
        except ExportRefused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except StopIteration:
            first = ""

        def body() -> Iterator[str]:
            if first:
                yield first
            yield from chunks

        return StreamingResponse(
            body(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="export.csv"'},
        )

    return app
