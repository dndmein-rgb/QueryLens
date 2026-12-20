"""HTTP API: auth endpoints, ``POST /query``, ``POST /rerun``, and ``POST /export.csv``.

Run with::

    uv run uvicorn querylens.api:create_app --factory --reload

``/query``, ``/rerun``, and ``/export.csv`` require a bearer access token.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import redis
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from querylens.analysis.intent import Intent, detect_intent
from querylens.analysis.service import AnalysisReport, fetch_data_end, run_analysis
from querylens.app import make_cache, make_graph
from querylens.audit import AuditRecord, write_audit
from querylens.auth.cookies import CookieSettings
from querylens.auth.denylist import Denylist
from querylens.auth.dependencies import AuthContext, make_current_user
from querylens.auth.ratelimit import LoginLimiter
from querylens.auth.routes import build_router
from querylens.auth.tokens import check_secret
from querylens.checkpoint import CheckpointStore
from querylens.config import Settings, load_settings
from querylens.databases.routes import build_database_router
from querylens.databases.store import DatabaseNotFound, resolve_dsn
from querylens.export import ExportRefused, stream_csv
from querylens.llm import LLM, build_llm
from querylens.observability import (
    NO_REQUEST,
    REQUEST_ID_HEADER,
    bind_request_id,
    configure_logging,
    configure_tracing,
    current_request_id,
    new_request_id,
    tracer,
)
from querylens.pipeline.conversation import Conversation
from querylens.pipeline.explain import JoinCheck
from querylens.pipeline.graph import Answer, PipelineGraph
from querylens.pipeline.session import RedisSessionStore, SessionStore
from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import run_query
from querylens.safety.pools import PoolRegistry, set_default_registry
from querylens.safety.validator import validate as validate_sql
from querylens.schema.introspect import introspect
from querylens.schema.models import Schema
from querylens.token_cap import DailyTokenCap

SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
FRESHNESS_TTL_SECONDS = 300
FRESHNESS_KEY = "querylens:data_end:{database}"
log = logging.getLogger("querylens.api")


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    database_id: str = Field(default="sample", max_length=64)
    session_id: str | None = Field(default=None, pattern=SESSION_ID_PATTERN)


class RerunRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=5000)
    database_id: str = Field(default="sample", max_length=64)


class ExportRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=5000)
    database_id: str = Field(default="sample", max_length=64)


class JoinOut(BaseModel):
    left: str
    right: str
    confidence: str
    reason: str


class AttemptOut(BaseModel):
    number: int
    error_category: str | None
    tokens: int
    rule: str | None = None


class AnalysisOut(BaseModel):
    kind: str
    grounded: bool
    summary_source: str
    totals: dict[str, Any] | None = None
    anomalies: list[dict[str, Any]] = Field(default_factory=list)


class QueryResponse(BaseModel):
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
    attempt_log: list[AttemptOut] = Field(default_factory=list)
    chart: dict[str, Any] | None = None
    chart_skipped: str | None = None
    analysis: AnalysisOut | None = None
    data_through: str | None = None


def _join_out(check: JoinCheck) -> JoinOut:
    return JoinOut(
        left=check.left, right=check.right, confidence=check.confidence, reason=check.reason
    )


def _answer_response(session_id: str, result: Answer, data_through: str | None) -> QueryResponse:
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
        attempt_log=[
            AttemptOut(
                number=a.number,
                error_category=a.error_category,
                tokens=a.tokens,
                rule=a.rule,
            )
            for a in result.attempt_log
        ],
        chart=result.chart,
        chart_skipped=result.chart_skipped,
        data_through=data_through,
    )


def _analysis_response(
    session_id: str, report: AnalysisReport, data_through: str | None
) -> QueryResponse:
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
        data_through=data_through,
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


def _outcome(result: Answer) -> str:
    """Map a pipeline answer to an audit outcome."""
    if result.clarification_question is not None:
        return "clarify"
    if result.error_category == "validation":
        return "rejected"
    if result.error is not None:
        return "error"
    return "answered"


def _validation_rule(result: Answer) -> str | None:
    """The validation rule from the last failed attempt, if validation rejected SQL."""
    for record in reversed(result.attempt_log):
        if record.error_category == "validation":
            return record.rule
    return None


def create_app(
    settings: Settings | None = None,
    llm: LLM | None = None,
    schema_loader: Callable[[], str] | None = None,
    auth_connect: Callable[[], Any] | None = None,
    redis_client: Any | None = None,
) -> FastAPI:
    """Build the FastAPI application.

    Raises:
        ValueError: If the JWT secret is missing or too short, or no auth
            database is configured.
    """
    cfg = settings or load_settings()
    configure_logging()
    configure_tracing()
    check_secret(cfg.jwt_secret)
    if auth_connect is None and not cfg.auth_dsn:
        raise ValueError("QUERYLENS_AUTH_DSN must be set")

    model: LLM = llm or build_llm(cfg.provider, cfg.model)
    prose: LLM = llm or build_llm(cfg.provider, cfg.model, json_mode=False)

    if redis_client is None:
        if not cfg.redis_url:
            raise ValueError("QUERYLENS_REDIS_URL must be set for auth")
        redis_client = redis.Redis.from_url(cfg.redis_url, decode_responses=True)

    sessions: SessionStore = RedisSessionStore(redis_client)
    denylist = Denylist(store=redis_client)
    limiter = LoginLimiter(store=redis_client)
    token_cap = DailyTokenCap(store=redis_client, cap=cfg.daily_token_cap)

    registry = PoolRegistry(
        policy=cfg.policy,
        min_size=cfg.db_pool_min,
        max_size=cfg.db_pool_max,
        timeout_s=cfg.db_pool_timeout_s,
    )
    set_default_registry(registry)
    checkpoints: CheckpointStore | None = None
    if cfg.checkpoint_dsn:
        checkpoints = CheckpointStore(cfg.checkpoint_dsn)

    if auth_connect is None:
        dsn_auth = cfg.auth_dsn

        @contextmanager
        def connect() -> Iterator[psycopg.Connection[Any]]:
            with psycopg.connect(dsn_auth) as conn:
                yield conn

        auth_connect = connect

    current_user = make_current_user(cfg.jwt_secret, denylist)

    graphs: dict[str, PipelineGraph] = {}
    lock = threading.Lock()

    def graph_for(database_id: str, dsn: str) -> PipelineGraph:
        with lock:
            graph = graphs.get(dsn)
            if graph is None:
                graph = make_graph(
                    dsn=dsn,
                    llm=model,
                    policy=cfg.policy,
                    sample_allowlist=cfg.sample_allowlist,
                    schema_loader=schema_loader,
                    cache=make_cache(cfg.redis_url, database_id),
                    registry=registry,
                    checkpointer=checkpoints.saver if checkpoints else None,
                )
                graphs[dsn] = graph
            return graph

    def resolve_database(user_id: Any, database_id: str) -> str:
        """Return the DSN for a database id, or raise 404."""
        dsn = cfg.databases.get(database_id)
        if dsn is not None:
            return dsn
        if not cfg.encryption_key:
            raise HTTPException(status_code=404, detail=f"unknown database_id {database_id!r}")
        try:
            with auth_connect() as conn:
                return resolve_dsn(conn, user_id, database_id, cfg.encryption_key)
        except DatabaseNotFound:
            raise HTTPException(
                status_code=404, detail=f"unknown database_id {database_id!r}"
            ) from None

    def data_through(database_id: str, dsn: str) -> str | None:
        """Last order date, cached in Redis for a few minutes to avoid a query per question."""
        key = FRESHNESS_KEY.format(database=database_id)
        cached = redis_client.get(key)
        if cached is not None:
            return cached.decode() if isinstance(cached, bytes) else str(cached)
        try:
            end = fetch_data_end(dsn, cfg, registry=registry)
        except Exception:
            log.warning("data freshness lookup failed", extra={"stage": "api"})
            return None
        if end is None:
            return None
        value = end.isoformat()
        redis_client.set(key, value, ex=FRESHNESS_TTL_SECONDS)
        return value

    def run_analysis_turn(
        conversation: Conversation,
        question: str,
        intent: Intent,
        dsn: str,
        database_id: str,
    ) -> QueryResponse:
        structure: Schema | None
        try:
            structure = introspect(
                dsn,
                sample_allowlist=cfg.sample_allowlist,
                pool_connection=registry.connection,
            )
        except Exception:
            log.warning("schema introspection failed; joins will be marked uncertain")
            structure = None
        try:
            with tracer().start_as_current_span("analysis.run") as span:
                span.set_attribute("analysis.kind", intent.kind)
                report = run_analysis(
                    intent, dsn, cfg, prose, date.today(), structure, registry=registry
                )
        except ExecutionError as exc:
            log.warning("analysis failed: %s", exc.category)
            return _error_response(conversation.session_id, exc.message, exc.category)
        except ValidationError as exc:
            return _error_response(conversation.session_id, exc.message, "validation")
        conversation.record_turn(
            question, report.sql, report.summary, report.columns, len(report.rows)
        )
        return _analysis_response(conversation.session_id, report, data_through(database_id, dsn))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        registry.close()
        if checkpoints is not None:
            checkpoints.close()

    app = FastAPI(title="QueryLens", version="0.8.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "Authorization", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )

    @app.middleware("http")
    async def request_id_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = new_request_id(request.headers.get(REQUEST_ID_HEADER))
        with bind_request_id(request_id):
            response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response

    app.include_router(
        build_router(
            connect=auth_connect,
            secret=cfg.jwt_secret,
            denylist=denylist,
            limiter=limiter,
            current_user=current_user,
            cookies=CookieSettings(secure=cfg.cookie_secure),
        )
    )
    app.include_router(
        build_database_router(
            connect=auth_connect,
            current_user=current_user,
            encryption_key=cfg.encryption_key,
            builtin=dict(cfg.databases),
        )
    )

    def audit(
        *,
        request_id: str,
        user_id: Any,
        req: QueryRequest,
        session_id: str | None,
        outcome: str,
        started: float,
        sql: str | None = None,
        error_category: str | None = None,
        validation_rule: str | None = None,
        row_count: int | None = None,
        tokens: int = 0,
    ) -> None:
        """Write one audit row. Never raises, so auditing cannot break an answer."""
        record = AuditRecord(
            request_id=request_id,
            user_id=user_id,
            database_id=req.database_id,
            session_id=session_id,
            question=req.question,
            sql=sql,
            outcome=outcome,
            error_category=error_category,
            validation_rule=validation_rule,
            row_count=row_count,
            tokens=tokens,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        try:
            write_audit(auth_connect, record)
        except Exception:
            log.exception("audit write failed", extra={"stage": "audit"})

    def audit_rerun(
        *,
        request_id: str,
        user_id: Any,
        req: RerunRequest,
        outcome: str,
        started: float,
        error_category: str | None = None,
        row_count: int | None = None,
    ) -> None:
        """Audit one re-run. Re-runs spend no tokens. Never raises."""
        record = AuditRecord(
            request_id=request_id,
            user_id=user_id,
            database_id=req.database_id,
            session_id=None,
            question=f"[rerun] {req.sql}",
            sql=req.sql,
            outcome=outcome,
            error_category=error_category,
            validation_rule=None,
            row_count=row_count,
            tokens=0,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        try:
            write_audit(auth_connect, record)
        except Exception:
            log.exception("audit write failed", extra={"stage": "audit"})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/query", response_model=QueryResponse)
    def query(req: QueryRequest, request: Request) -> QueryResponse:
        started = time.perf_counter()
        request_id = current_request_id() or NO_REQUEST
        auth: AuthContext = current_user(request)
        try:
            dsn = resolve_database(auth.user_id, req.database_id)
        except HTTPException:
            audit(
                request_id=request_id,
                user_id=auth.user_id,
                req=req,
                session_id=None,
                outcome="rejected",
                started=started,
                error_category="unknown_database",
            )
            raise
        log.info("query received", extra={"stage": "api", "category": req.database_id})

        conversation = Conversation(graph_for(req.database_id, dsn), sessions, req.session_id)
        session_id = conversation.session_id

        if token_cap.is_exhausted():
            audit(
                request_id=request_id,
                user_id=auth.user_id,
                req=req,
                session_id=session_id,
                outcome="capped",
                started=started,
                error_category="cap",
            )
            return _error_response(
                session_id,
                "The daily usage limit has been reached. Please try again tomorrow.",
                "cap",
            )

        with tracer().start_as_current_span("api.query") as span:
            span.set_attribute("request.id", request_id)
            span.set_attribute("database.id", req.database_id)

            if conversation.pending is None:
                intent = detect_intent(req.question)
                if intent.kind != "none":
                    response = run_analysis_turn(
                        conversation, req.question, intent, dsn, req.database_id
                    )
                    token_cap.record(response.tokens)
                    audit(
                        request_id=request_id,
                        user_id=auth.user_id,
                        req=req,
                        session_id=session_id,
                        outcome="error" if response.error else "answered",
                        started=started,
                        sql=response.sql,
                        error_category=response.error_category,
                        row_count=len(response.rows),
                        tokens=response.tokens,
                    )
                    return response

            try:
                result = conversation.ask(req.question)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

            token_cap.record(result.tokens)
            outcome = _outcome(result)
            audit(
                request_id=request_id,
                user_id=auth.user_id,
                req=req,
                session_id=session_id,
                outcome=outcome,
                started=started,
                sql=result.sql,
                error_category=result.error_category,
                validation_rule=_validation_rule(result),
                row_count=None if result.error else len(result.rows),
                tokens=result.tokens,
            )
            log.info(
                "query answered",
                extra={
                    "stage": "api",
                    "attempt": result.attempts,
                    "category": result.error_category,
                },
            )
            return _answer_response(session_id, result, data_through(req.database_id, dsn))

    @app.post("/rerun", response_model=QueryResponse)
    def rerun(req: RerunRequest, request: Request) -> QueryResponse:
        """Run SQL the user already saw, through the same validator and executor.

        The model is not called and no tokens are spent. Every run is audited.
        """
        started = time.perf_counter()
        request_id = current_request_id() or NO_REQUEST
        auth: AuthContext = current_user(request)
        dsn = resolve_database(auth.user_id, req.database_id)
        try:
            validated = validate_sql(req.sql, cfg.policy)
            result = run_query(dsn, validated, cfg.policy, registry=registry)
        except ValidationError as exc:
            audit_rerun(
                request_id=request_id,
                user_id=auth.user_id,
                req=req,
                outcome="rejected",
                started=started,
                error_category="validation",
            )
            return _error_response("rerun", exc.message, "validation")
        except ExecutionError as exc:
            audit_rerun(
                request_id=request_id,
                user_id=auth.user_id,
                req=req,
                outcome="error",
                started=started,
                error_category=exc.category,
            )
            return _error_response("rerun", exc.message, exc.category)

        audit_rerun(
            request_id=request_id,
            user_id=auth.user_id,
            req=req,
            outcome="answered",
            started=started,
            row_count=len(result.rows),
        )
        return QueryResponse(
            session_id="rerun",
            sql=validated.sql,
            explanation="Re-run of the SQL shown with the answer.",
            assumptions=[],
            columns=list(result.columns),
            rows=[list(r) for r in result.rows],
            truncated=result.truncated,
            error=None,
            error_category=None,
            tokens=0,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
            data_through=data_through(req.database_id, dsn),
        )

    @app.post("/export.csv")
    def export_csv(req: ExportRequest, request: Request) -> StreamingResponse:
        auth: AuthContext = current_user(request)
        dsn = resolve_database(auth.user_id, req.database_id)

        chunks = stream_csv(dsn, req.sql, cfg.policy, registry=registry)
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

    web_dir = Path(__file__).resolve().parents[2] / "web" / "out"
    if web_dir.is_dir():
        # Mounted last so API routes (/query, /auth, /databases, ...) match first.
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

    return app


def default_app() -> FastAPI:
    """Entry point for `uvicorn querylens.api:create_app --factory`."""
    return create_app()
