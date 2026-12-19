"""Revoked access tokens, kept in Redis only until they would have expired."""

from __future__ import annotations

import datetime as dt
from typing import Protocol

from redis.typing import KeyT

DENY_PREFIX = "querylens:denylist:"


class _Store(Protocol):
    def set(self, name: KeyT, value: str, ex: int | None = None) -> object: ...
    def exists(self, *names: KeyT) -> int: ...


class Denylist:
    """Denies a token id until its natural expiry, then forgets it.

    Args:
        store: A Redis client, or any object with `set` and `exists`.
    """

    def __init__(self, store: _Store) -> None:
        self._store = store

    def revoke(self, jti: str, expires_at: dt.datetime, now: dt.datetime | None = None) -> None:
        current = now or dt.datetime.now(dt.UTC)
        remaining = int((expires_at - current).total_seconds())
        if remaining <= 0:
            return
        self._store.set(DENY_PREFIX + jti, "1", ex=remaining)

    def is_revoked(self, jti: str) -> bool:
        return self._store.exists(DENY_PREFIX + jti) == 1
