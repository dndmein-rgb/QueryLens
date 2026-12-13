"""Interactive terminal conversation: ``querylens chat``."""

from __future__ import annotations

import redis

from querylens.app import make_cache, make_graph
from querylens.cli import print_answer
from querylens.config import Settings
from querylens.llm import build_llm
from querylens.pipeline.conversation import Conversation
from querylens.pipeline.session import MemorySessionStore, RedisSessionStore, SessionStore

EXIT_WORDS = frozenset({"exit", "quit"})


def make_session_store(redis_url: str | None) -> SessionStore:
    """Use Redis when configured, so sessions survive restarts. Otherwise keep them in memory."""
    if not redis_url:
        return MemorySessionStore()
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    return RedisSessionStore(client)


def run_chat(settings: Settings, db: str, session_id: str | None = None) -> int:
    """Read questions from the terminal until the user exits.

    Args:
        settings: Runtime settings.
        db: A database id from ``settings.databases``.
        session_id: A session to resume. Requires Redis to have been saved to.

    Returns:
        0 when the user exits.
    """
    graph = make_graph(
        dsn=settings.databases[db],
        llm=build_llm(settings.provider, settings.model),
        policy=settings.policy,
        sample_allowlist=settings.sample_allowlist,
        cache=make_cache(settings.redis_url, db),
    )
    conversation = Conversation(graph, make_session_store(settings.redis_url), session_id)
    print(f"session {conversation.session_id} (type 'exit' to quit)")

    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            break
        if not text:
            continue
        if text.lower() in EXIT_WORDS:
            break
        print_answer(conversation.ask(text))
        print()
    return 0
