"""Session and follow-up tests. Offline: the LLM is scripted, the schema is stubbed,
and the DSN is unreachable, so nothing can execute.
"""

import json
from datetime import date

from redis.typing import KeyT

from querylens.app import make_graph
from querylens.llm import ScriptedLLM
from querylens.pipeline.conversation import Conversation
from querylens.pipeline.prompt import build_user_prompt
from querylens.pipeline.session import (
    MemorySessionStore,
    PendingClarification,
    RedisSessionStore,
    Session,
    Turn,
)

STUB_SCHEMA = "regions\n  id int PK\n  name text"
UNUSED_DSN = "postgresql://unused"
TODAY = date(2026, 7, 1)
CLARIFY = json.dumps(
    {
        "kind": "clarify",
        "question": "Which region?",
        "options": ["Sales region", "Home region"],
    }
)


def _conversation(
    llm: ScriptedLLM,
    store: MemorySessionStore,
    session_id: str | None = None,
) -> Conversation:
    graph = make_graph(dsn=UNUSED_DSN, llm=llm, schema_loader=lambda: STUB_SCHEMA)
    return Conversation(graph, store, session_id, today=TODAY)


def test_session_round_trips_through_json() -> None:
    session = Session(
        session_id="s1",
        turns=[Turn("q", "SELECT 1", "x", ("n",), 1)],
        clarifications=["a note"],
        pending=PendingClarification("q", "Which?", ("a", "b")),
    )
    assert Session.from_json(session.to_json()) == session


def test_clarification_is_stored_as_pending() -> None:
    store = MemorySessionStore()
    conversation = _conversation(ScriptedLLM([CLARIFY]), store)
    conversation.ask("How many orders per region?")
    stored = store.load(conversation.session_id)
    assert stored is not None
    assert stored.pending is not None
    assert stored.pending.options == ("Sales region", "Home region")


def test_numbered_reply_resolves_the_pending_clarification() -> None:
    store = MemorySessionStore()
    llm = ScriptedLLM([CLARIFY, CLARIFY])
    conversation = _conversation(llm, store)
    conversation.ask("How many orders per region?")
    conversation.ask("2")

    _, user = llm.calls[1]
    assert "How many orders per region?" in user
    assert "Answer: Home region" in user
    stored = store.load(conversation.session_id)
    assert stored is not None
    assert len(stored.clarifications) == 1


def test_resumed_session_keeps_its_pending_question() -> None:
    store = MemorySessionStore()
    first = _conversation(ScriptedLLM([CLARIFY]), store)
    first.ask("How many orders per region?")

    resumed = _conversation(ScriptedLLM([CLARIFY]), store, session_id=first.session_id)
    stored = store.load(resumed.session_id)
    assert stored is not None
    assert stored.pending is not None


def test_history_is_rendered_into_the_prompt_without_rows() -> None:
    turn = Turn(
        "How many orders?",
        "SELECT COUNT(*) AS n FROM orders",
        "Counts orders.",
        ("n",),
        1,
    )
    prompt = build_user_prompt("Break that down by region.", STUB_SCHEMA, TODAY, history=[turn])
    assert "Previous turns in this session" in prompt
    assert "SELECT COUNT(*) AS n FROM orders" in prompt
    assert "Rows returned: 1" in prompt


class FakeRedis:
    """Stands in for a Redis client. Stores bytes, like a non-decoding client."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.ttls: dict[str, int | None] = {}

    def get(self, name: KeyT) -> bytes | None:
        return self.data.get(str(name))

    def set(self, name: KeyT, value: str, ex: int | None = None) -> bool:
        self.data[str(name)] = value.encode()
        self.ttls[str(name)] = ex
        return True


def test_redis_store_sets_ttl_and_decodes_bytes() -> None:
    client = FakeRedis()
    store = RedisSessionStore(client, ttl_seconds=60)
    store.save(Session(session_id="abc"))

    assert client.ttls["querylens:session:abc"] == 60
    assert store.load("abc") == Session(session_id="abc")
    assert store.load("missing") is None
