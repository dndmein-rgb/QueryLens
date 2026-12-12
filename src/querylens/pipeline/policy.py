"""Retry limits for the correction loop, kept as data so tests can vary them."""

from __future__ import annotations

from dataclasses import dataclass, field

#: Error categories that never trigger a retry.
NON_RETRYABLE: frozenset[str] = frozenset({"timeout", "permission", "clarification"})

#: Categories that get one retry only, because repeating them rarely helps.
SINGLE_RETRY: frozenset[str] = frozenset({"cost"})


@dataclass(frozen=True)
class RetryPolicy:
    """Limits on the correction loop.

    Attributes:
        max_attempts: Total generation attempts per question, including the first.
        token_budget: Total tokens allowed across all attempts for one question.
        retryable: Categories that may trigger a retry.
    """

    max_attempts: int = 3
    token_budget: int = 6000
    retryable: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"generation", "validation", "syntax", "database", "cost"}
        )
    )

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.token_budget < 1:
            raise ValueError("token_budget must be positive")

    def should_retry(self, category: str, attempts: int, tokens: int) -> bool:
        """Decide whether another attempt is allowed.

        Args:
            category: The error category of the last failure.
            attempts: Attempts already made, including the one that failed.
            tokens: Tokens spent so far across all attempts.

        Returns:
            True if another attempt is allowed under every limit.
        """
        if category in NON_RETRYABLE or category not in self.retryable:
            return False
        if attempts >= self.max_attempts:
            return False
        if tokens >= self.token_budget:
            return False
        if category in SINGLE_RETRY and attempts >= 2:
            return False
        return True
