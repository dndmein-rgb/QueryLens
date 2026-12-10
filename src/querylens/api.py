"""HTTP API: ``POST /query`` answers a question against a registered database.

Run it with::

    uv run uvicorn querylens.api:create_app --factory --reload

The factory form lets tests inject a scripted LLM and a stub schema loader.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from querylens.app import make_graph
from querylens.config import Settings, load_settings
from querylens.llm import LLM, build_llm
from querylens.pipeline.graph import answer


class QueryRequest(BaseModel):
    """Body of ``POST /query``.

    Attributes:
        question: The natural-language question, capped to limit abuse.
        database_id: A key from `Settings.databases`.
    """

    question: str = Field(min_length=1, max_length=500)
    database_id: str = Field(default="sample", max_length=64)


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
    tokens: int
    latency_ms: float


def create_app(
    settings: Settings | None = None,
    llm: LLM | None = None,
    schema_loader: Callable[[], str] | None = None,
) -> FastAPI:
    """Build the FastAPI application.

    Args:
        settings: Runtime settings. Defaults to `load_settings()`.
        llm: The model interface. Defaults to the configured provider.
        schema_loader: Optional override for schema loading, used in tests.

    Returns:
        A configured FastAPI app with one compiled pipeline per database.
    """
    settings = settings or load_settings()
    llm = llm or build_llm(settings.provider, settings.model)
    graphs = {
        name: make_graph(
            dsn=dsn,
            llm=llm,
            policy=settings.policy,
            sample_allowlist=settings.sample_allowlist,
            schema_loader=schema_loader,
        )
        for name, dsn in settings.databases.items()
    }

    app = FastAPI(title="QueryLens", version="0.1.0")

    @app.post("/query", response_model=QueryResponse)
    def query(req: QueryRequest) -> QueryResponse:
        """Answer a question. Failures are returned in the body with an error category."""
        graph = graphs.get(req.database_id)
        if graph is None:
            raise HTTPException(
                status_code=404,
                detail=f"unknown database_id {req.database_id!r}",
            )
        result = answer(graph, req.question)
        return QueryResponse(
            sql=result.sql,
            explanation=result.explanation,
            assumptions=list(result.assumptions),
            columns=list(result.columns),
            rows=[list(row) for row in result.rows],
            truncated=result.truncated,
            error=result.error,
            error_category=result.error_category,
            tokens=result.tokens,
            latency_ms=result.latency_ms,
        )

    return app
