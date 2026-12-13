"""Per-session memory of clarification answers.

A user's answer to "home region or order region?" should hold for the rest of
the conversation. This store keeps that answer keyed by a normalized form of
the question, so "How many customers live in each region?" and
"how many customers  live in each region" map to the same entry.

Storage is in memory for now. Milestone 7 moves sessions to Redis with a TTL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_WHITESPACE = re.compile(r"\s+")


def normalize_question(question: str) -> str:
    """Lowercase, trim, and collapse whitespace so equivalent questions share a key.

    Args:
        question: The raw question text.

    Returns:
        The normalized key.
    """
    return _WHITESPACE.sub(" ", question.strip().lower())


@dataclass
class SessionMemory:
    """Clarification answers for one conversation.

    Attributes:
        answers: Maps a normalized question to the user's chosen answer text.
    """

    answers: dict[str, str] = field(default_factory=dict)

    def remember(self, question: str, answer: str) -> None:
        """Store the user's answer to a clarifying question.

        Args:
            question: The original question the clarification was about.
            answer: The option or free-text answer the user chose.

        Raises:
            ValueError: If the answer is empty.
        """
        if not answer.strip():
            raise ValueError("answer cannot be empty")
        self.answers[normalize_question(question)] = answer.strip()

    def as_prompt_context(self) -> dict[str, str]:
        """Return the answers in the form `build_user_prompt` expects.

        Returns:
            A copy of the stored answers.
        """
        return dict(self.answers)
