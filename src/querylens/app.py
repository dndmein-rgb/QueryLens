"""Wiring: builds the pipeline from settings. The CLI, API, and evals all use this."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from querylens.llm import LLM
from querylens.pipeline.graph import PipelineDeps, PipelineGraph, build_graph
from querylens.safety.policy import Policy
from querylens.schema.introspect import introspect
from querylens.schema.serialize import render_schema


def make_schema_loader(
    dsn: str,
    sample_allowlist: Iterable[tuple[str, str]] = (),
) -> Callable[[], str]:
    """Return a function that renders the schema, reading the database once.

    The result is memoized for the life of the loader. Phase 2 replaces this
    with the Redis cache keyed by `cache_key`.

    Args:
        dsn: Connection string for introspection.
        sample_allowlist: Columns whose values may be sampled into the prompt.

    Returns:
        A zero-argument function returning the rendered schema text.
    """
    allowlist = tuple(sample_allowlist)
    memo: dict[str, str] = {}

    def load() -> str:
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
) -> PipelineGraph:
    """Build a ready-to-use pipeline for one database.

    Args:
        dsn: Read-only connection string for the target database.
        llm: Any object satisfying the `LLM` protocol.
        policy: Safety limits. Defaults to `Policy()`.
        sample_allowlist: Columns that may be sampled into the prompt.
        schema_loader: Overrides schema loading. Tests use this to avoid a database.

    Returns:
        A compiled LangGraph pipeline.
    """
    loader = schema_loader or make_schema_loader(dsn, sample_allowlist)
    deps = PipelineDeps(llm=llm, load_schema=loader, dsn=dsn, policy=policy or Policy())
    return build_graph(deps)
