"""A conversation: several questions in one session, with follow-ups and clarification replies."""

from __future__ import annotations

import uuid
from datetime import date

from querylens.pipeline.graph import Answer, PipelineGraph, answer
from querylens.pipeline.session import (
    MAX_CLARIFICATIONS,
    MAX_TURNS,
    PendingClarification,
    Session,
    SessionStore,
    Turn,
)


def _resolve_choice(text: str, options: tuple[str, ...]) -> str:
    """Turn a numeric reply into the option it selects. Other text passes through."""
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < len(options):
            return options[index]
    return text


class Conversation:
    """Runs questions against a pipeline and keeps the session up to date.

    Args:
        graph: A compiled pipeline.
        store: Where the session is loaded from and saved to.
        session_id: An existing session to resume, or None to start a new one.
        today: Reference date for relative periods. Defaults to the real date.
    """

    def __init__(
        self,
        graph: PipelineGraph,
        store: SessionStore,
        session_id: str | None = None,
        today: date | None = None,
    ) -> None:
        self._graph = graph
        self._store = store
        self._today = today
        loaded = store.load(session_id) if session_id else None
        if loaded is None:
            loaded = Session(session_id=session_id or uuid.uuid4().hex)
        self._session = loaded

    @property
    def session_id(self) -> str:
        return self._session.session_id

    @property
    def pending(self) -> PendingClarification | None:
        """The clarification waiting for a reply, or None."""
        return self._session.pending

    def ask(self, text: str) -> Answer:
        """Handle one user message: a new question, or a reply to a pending clarification.

        Args:
            text: What the user typed.

        Returns:
            The pipeline's answer for the question in effect.

        Raises:
            ValueError: If the text is empty.
        """
        text = text.strip()
        if not text:
            raise ValueError("Message cannot be empty")

        pending = self._session.pending
        if pending is not None:
            question = pending.question
            self._record_clarification(pending, text)
        else:
            question = text

        result = answer(
            self._graph,
            question,
            self._today,
            clarifications=self._session.clarifications,
            history=self._session.turns[-MAX_TURNS:],
            session_id=self._session.session_id,
        )
        self._record(question, result)
        self._store.save(self._session)
        return result

    def record_turn(
        self,
        question: str,
        sql: str,
        explanation: str,
        columns: tuple[str, ...],
        row_count: int,
    ) -> None:
        """Record an answer produced outside the SQL pipeline, such as an analysis.

        This lets a follow-up like "break that down by channel" start from the
        analysis's SQL, the same way it would after an ordinary answer.
        """
        turn = Turn(
            question=question,
            sql=sql,
            explanation=explanation,
            columns=columns,
            row_count=row_count,
        )
        self._session.turns = [*self._session.turns, turn][-MAX_TURNS:]
        self._store.save(self._session)

    def _record_clarification(self, pending: PendingClarification, reply: str) -> None:
        """Store the user's choice and clear the pending question."""
        choice = _resolve_choice(reply, pending.options)
        note = f"For '{pending.question}': {pending.prompt} Answer: {choice}"
        self._session.clarifications = [*self._session.clarifications, note][-MAX_CLARIFICATIONS:]
        self._session.pending = None

    def _record(self, question: str, result: Answer) -> None:
        """Update the session from one answer: pending question, or a new turn on success."""
        if result.clarification_question is not None:
            self._session.pending = PendingClarification(
                question=question,
                prompt=result.clarification_question,
                options=result.clarification_options,
            )
            return
        if result.error is None and result.sql:
            turn = Turn(
                question=question,
                sql=result.sql,
                explanation=result.explanation,
                columns=result.columns,
                row_count=len(result.rows),
            )
            self._session.turns = [*self._session.turns, turn][-MAX_TURNS:]
