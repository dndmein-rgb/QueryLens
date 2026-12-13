"""Conversation state: recent turns, clarification answers, and any pending question.

State lives behind a `SessionStore`. Redis is the production store, with a TTL
so abandoned sessions expire. The in-memory store serves tests and single-process
runs. Result rows are never stored, only SQL and column names.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from redis.typing import KeyT

#: Turns shown to the model. Older turns stay stored but do not enter the prompt.
MAX_TURNS = 3

#: Clarification answers kept per session. The oldest are dropped first.
MAX_CLARIFICATIONS = 10

#: Idle lifetime of a stored session, in seconds.
SESSION_TTL_SECONDS = 30 * 60


@dataclass(frozen=True)
class Turn:
    """One answered question. Rows are deliberately absent.

    Attributes:
        question: The question as the user asked it.
        sql: The SQL that answered it.
        explanation: The model's description of that SQL.
        columns: Output column names, so follow-ups can refer to them.
        row_count: Rows returned, for context only.
    """

    question: str
    sql: str
    explanation: str
    columns: tuple[str, ...]
    row_count: int


@dataclass(frozen=True)
class PendingClarification:
    """A question the pipeline asked the user and is waiting to hear back on.

    Attributes:
        question: The original question that triggered the clarification.
        prompt: The clarifying question shown to the user.
        options: The choices offered. A numeric reply selects one by position.
    """

    question: str
    prompt: str
    options: tuple[str, ...]


@dataclass
class Session:
    """Everything remembered about one conversation.

    Attributes:
        session_id: Stable identifier, used as the storage key.
        turns: Answered questions, oldest first.
        clarifications: The user's answers to clarifying questions.
        pending: A clarification waiting for a reply, or None.
    """

    session_id: str
    turns: list[Turn] = field(default_factory=list)
    clarifications: list[str] = field(default_factory=list)
    pending: PendingClarification | None = None

    def to_json(self) -> str:
        """Serialize the session for storage."""
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> Session:
        """Rebuild a session from its stored form."""
        data: dict[str, Any] = json.loads(raw)
        pending_raw: dict[str, Any] | None = data["pending"]
        return cls(
            session_id=data["session_id"],
            turns=[
                Turn(
                    question=t["question"],
                    sql=t["sql"],
                    explanation=t["explanation"],
                    columns=tuple(t["columns"]),
                    row_count=t["row_count"],
                )
                for t in data["turns"]
            ],
            clarifications=list(data["clarifications"]),
            pending=None
            if pending_raw is None
            else PendingClarification(
                question=pending_raw["question"],
                prompt=pending_raw["prompt"],
                options=tuple(pending_raw["options"]),
            ),
        )


class SessionStore(Protocol):
    """Where sessions are kept between questions."""

    def load(self, session_id: str) -> Session | None:
        """Return the stored session, or None if it is unknown or has expired."""
        ...

    def save(self, session: Session) -> None:
        """Persist the session, replacing any earlier copy."""
        ...


class _TextStore(Protocol):
    """The subset of a Redis client the store uses. Tests supply a fake."""

    def get(self, name: KeyT) -> bytes | str | None: ...

    def set(self, name: KeyT, value: str, ex: int | None = None) -> object: ...


def _key(session_id: str) -> str:
    return f"querylens:session:{session_id}"


class MemorySessionStore:
    """Keeps sessions in process memory. Lost when the process exits."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def load(self, session_id: str) -> Session | None:
        raw = self._data.get(session_id)
        return None if raw is None else Session.from_json(raw)

    def save(self, session: Session) -> None:
        self._data[session.session_id] = session.to_json()


class RedisSessionStore:
    """Keeps sessions in Redis as JSON, expiring after an idle TTL.

    Args:
        client: A Redis client. Any object with ``get`` and ``set`` works.
        ttl_seconds: Idle lifetime, refreshed on every save.
    """

    def __init__(self, client: _TextStore, ttl_seconds: int = SESSION_TTL_SECONDS) -> None:
        self._client = client
        self._ttl = ttl_seconds

    def load(self, session_id: str) -> Session | None:
        raw = self._client.get(_key(session_id))
        if raw is None:
            return None
        text = raw.decode() if isinstance(raw, bytes) else raw
        return Session.from_json(text)

    def save(self, session: Session) -> None:
        self._client.set(_key(session.session_id), session.to_json(), ex=self._ttl)
