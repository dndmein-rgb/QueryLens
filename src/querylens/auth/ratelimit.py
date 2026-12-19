"""Fixed-window login rate limiting in Redis.

Counts failed logins per email and per client IP. Once a window's limit is
reached, further attempts are refused until the window resets.
"""

from __future__ import annotations

from typing import Protocol

from redis.typing import KeyT

LOGIN_WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_EMAIL = 5
MAX_FAILURES_PER_IP = 50


class _Counter(Protocol):
    def incr(self, name: KeyT, amount: int = 1) -> int: ...
    def expire(self, name: KeyT, time: int) -> object: ...
    def get(self, name: KeyT) -> bytes | str | None: ...
    def delete(self, *names: KeyT) -> object: ...


class LoginLimiter:
    """Tracks failed logins and reports when an email or IP is locked out.

    Args:
        store: A Redis client with `incr`, `expire`, and `get`.
    """

    def __init__(self, store: _Counter) -> None:
        self._store = store

    def _count(self, key: str) -> int:
        raw = self._store.get(key)
        if raw is None:
            return 0
        return int(raw)

    def is_locked(self, email: str, ip: str) -> bool:
        return (
            self._count(f"querylens:login:email:{email}") >= MAX_FAILURES_PER_EMAIL
            or self._count(f"querylens:login:ip:{ip}") >= MAX_FAILURES_PER_IP
        )

    def record_failure(self, email: str, ip: str) -> None:
        for key, _limit in (
            (f"querylens:login:email:{email}", MAX_FAILURES_PER_EMAIL),
            (f"querylens:login:ip:{ip}", MAX_FAILURES_PER_IP),
        ):
            count = self._store.incr(key)
            if count == 1:
                self._store.expire(key, LOGIN_WINDOW_SECONDS)

    def reset_email(self, email: str) -> None:
        """Clear the per-email counter after a successful login."""
        self._store.delete(f"querylens:login:email:{email}")
