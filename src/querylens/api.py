"""HTTP API: ``POST /query`` answers a question against a registered database.

Run it with::

    uv run uvicorn querylens.api:create_app --factory --reload

Pipelines are built on first use, not at startup. A bad database address then
fails one request with a clear error, instead of crashing the whole app.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from querylens.app import make_cache, make_graph
from querylens.config import Settings, load_settings
from querylens.llm import LLM, build_llm
from querylens.pipeline.explain import JoinCheck
from querylens.pipeline.graph import PipelineGraph, answer


class QueryRequest(BaseModel):
    """Body of ``POST /query``.

    Attributes:
        question: The natural-language question, capped to limit abuse.
        database_id: A key from `Settings.databases`.
    """

    question: str = Field(min_length=1, max_length=500)
    database_id: str = Field(default="sample", max_length=64)
    clarifications: list[str] = Field(default_factory=list, max_length=5)


class QueryResponse(BaseModel):
    """Body returned by ``POST /query``.

    Money values arrive as strings because Pydantic serializes `Decimal` that
    way. Floats would introduce rounding error in the response.
    """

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


class JoinOut(BaseModel):
    """One join check, as returned to clients."""

    left: str
    right: str
    confidence: str
    reason: str


def _join_out(check: JoinCheck) -> JoinOut:
    return JoinOut(
        left=check.left,
        right=check.right,
        confidence=check.confidence,
        reason=check.reason,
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
        A configured FastAPI app. Pipelines are created per database on demand.
    """
    cfg = settings or load_settings()
    model: LLM = llm or build_llm(cfg.provider, cfg.model)

    graphs: dict[str, PipelineGraph] = {}
    lock = threading.Lock()

    def graph_for(database_id: str) -> PipelineGraph | None:
        """Return the pipeline for a database, building it on first use."""
        dsn = cfg.databases.get(database_id)

        if dsn is None:
            return None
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

    app = FastAPI(title="QueryLens", version="0.1.0")

    @app.post("/query", response_model=QueryResponse)
    def query(req: QueryRequest) -> QueryResponse:
        """Answer a question. Failures are returned in the body with an error category."""
        graph = graph_for(req.database_id)
        if graph is None:
            raise HTTPException(
                status_code=404,
                detail=f"unknown database_id {req.database_id!r}",
            )
        result = answer(graph, req.question, clarifications=req.clarifications)
        return QueryResponse(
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
        )

    return app
