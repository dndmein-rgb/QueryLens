"""Wiring: builds the pipeline from settings. The CLI, API, and evals all use this."""

from __future__ import annotations

from collections.abc import Callable, Iterable

import redis

from querylens.llm import LLM
from querylens.pipeline.graph import PipelineDeps, PipelineGraph, build_graph
from querylens.pipeline.policy import RetryPolicy
from querylens.safety.policy import Policy
from querylens.schema.cache import SchemaCache
from querylens.schema.introspect import introspect
from querylens.schema.serialize import render_schema


def make_cache(redis_url: str | None, database: str) -> SchemaCache | None:
    """Build a Redis-backed cache, or None when no Redis URL is configured.

    Args:
        redis_url: Connection URL such as redis://localhost:6380/0.
        database: The database id used in keys.

    Returns:
        A cache, or None to run without one.
    """
    if not redis_url:
        return None
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    return SchemaCache(store=client, database=database)


def make_schema_loader(
    dsn: str,
    sample_allowlist: Iterable[tuple[str, str]] = (),
    cache: SchemaCache | None = None,
) -> Callable[[], str]:
    """Return a function that renders the schema, through the cache when one is given.

    Args:
        dsn: Connection string for introspection.
        sample_allowlist: Columns whose values may be sampled into the prompt.
        cache: Optional Redis-backed cache for rendered text.

    Returns:
        A zero-argument function returning the rendered schema text.
    """
    allowlist = tuple(sample_allowlist)
    memo: dict[str, str] = {}

    def load() -> str:
        if cache is not None:
            return cache.get_or_render(
                introspect(dsn, sample_allowlist=allowlist),
                render_schema,
            )
        if "text" not in memo:
            memo["text"] = render_schema(introspect(dsn, sample_allowlist=allowlist))
        return memo["text"]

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
) -> PipelineGraph:
    """Build a ready-to-use pipeline for one database.

    Args:
        dsn: Read-only connection string for the target database.
        llm: Any object satisfying the `LLM` protocol.
        policy: Safety limits. Defaults to `Policy()`.
        sample_allowlist: Columns that may be sampled into the prompt.
        schema_loader: Overrides schema loading. Tests use this to avoid a database.
        cache: Optional cache for rendered schema text.
        retry: Correction-loop limits. Defaults to `RetryPolicy()`.

    Returns:
        A compiled LangGraph pipeline.
    """
    loader = schema_loader or make_schema_loader(dsn, sample_allowlist, cache)
    deps = PipelineDeps(
        llm=llm,
        load_schema=loader,
        dsn=dsn,
        policy=policy or Policy(),
        retry=retry or RetryPolicy(),
    )
    return build_graph(deps)
