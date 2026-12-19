"""Wiring: builds the pipeline from settings. The CLI, API, and evals all use this."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import redis

from querylens.llm import LLM
from querylens.pipeline.graph import PipelineDeps, PipelineGraph, build_graph
from querylens.pipeline.policy import RetryPolicy
from querylens.safety.policy import Policy
from querylens.safety.pools import PoolRegistry
from querylens.schema.cache import SchemaCache
from querylens.schema.introspect import introspect
from querylens.schema.models import Schema
from querylens.schema.serialize import render_schema


def make_cache(redis_url: str | None, database: str) -> SchemaCache | None:
    """Build a Redis-backed cache, or None when no Redis URL is configured."""
    if not redis_url:
        return None
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    return SchemaCache(store=client, database=database)


def _pool_connection(
    registry: PoolRegistry | None,
) -> Callable[[str], Any] | None:
    return None if registry is None else registry.connection


def make_schema_loader(
    dsn: str,
    sample_allowlist: Iterable[tuple[str, str]] = (),
    cache: SchemaCache | None = None,
    registry: PoolRegistry | None = None,
) -> Callable[[], str]:
    """Return a function that renders the schema, through the cache when one is given."""
    allowlist = tuple(sample_allowlist)
    memo: dict[str, str] = {}
    pool_conn = _pool_connection(registry)

    def load() -> str:
        if cache is not None:
            return cache.get_or_render(
                introspect(dsn, sample_allowlist=allowlist, pool_connection=pool_conn),
                render_schema,
            )
        if "text" not in memo:
            memo["text"] = render_schema(
                introspect(dsn, sample_allowlist=allowlist, pool_connection=pool_conn)
            )
        return memo["text"]

    return load


def make_structure_loader(
    dsn: str,
    sample_allowlist: Iterable[tuple[str, str]] = (),
    registry: PoolRegistry | None = None,
) -> Callable[[], Schema]:
    """Return a function that introspects the database into a structured `Schema`."""
    allowlist = tuple(sample_allowlist)
    pool_conn = _pool_connection(registry)

    def load() -> Schema:
        return introspect(dsn, sample_allowlist=allowlist, pool_connection=pool_conn)

    return load


def make_graph(
    *,
    dsn: str,
    llm: LLM,
    policy: Policy | None = None,
    sample_allowlist: Iterable[tuple[str, str]] = (),
    schema_loader: Callable[[], str] | None = None,
    cache: SchemaCache | None = None,
    retry: RetryPolicy | None = None,
    structure_loader: Callable[[], Schema] | None = None,
    registry: PoolRegistry | None = None,
) -> PipelineGraph:
    """Build a ready-to-use pipeline for one database.

    Args:
        dsn: Read-only connection string for the target database.
        llm: Any object satisfying the `LLM` protocol.
        policy: Safety limits. Defaults to `Policy()`.
        sample_allowlist: Columns that may be sampled into the prompt.
        schema_loader: Overrides text schema loading. Tests use this.
        cache: Optional cache for rendered schema text.
        retry: Correction-loop limits. Defaults to `RetryPolicy()`.
        structure_loader: Overrides structured schema loading.
        registry: Pool registry for introspection and execution. When None,
            direct connections are used.

    Returns:
        A compiled LangGraph pipeline.
    """
    loader = schema_loader or make_schema_loader(dsn, sample_allowlist, cache, registry)
    structure = structure_loader
    if structure is None and schema_loader is None:
        structure = make_structure_loader(dsn, sample_allowlist, registry)
    deps = PipelineDeps(
        llm=llm,
        load_schema=loader,
        load_structure=structure,
        dsn=dsn,
        policy=policy or Policy(),
        retry=retry or RetryPolicy(),
        registry=registry,
    )
    return build_graph(deps)
