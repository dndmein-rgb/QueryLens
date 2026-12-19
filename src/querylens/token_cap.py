"""Daily token cap, enforced before any model call.

Usage is counted per UTC day in Redis. The check happens before the graph
runs, so an over-cap question makes no LLM call at all.
"""

from __future__ import annotations

import datetime as dt
from typing import Protocol

from redis.typing import KeyT

KEY_PREFIX = "querylens:tokens:"


class _Counter(Protocol):
    def get(self, name: KeyT) -> bytes | str | None: ...
    def incrby(self, name: KeyT, amount: int = 1) -> int: ...
    def expire(self, name: KeyT, time: int) -> object: ...


def _today_key(now: dt.datetime) -> str:
    return f"{KEY_PREFIX}{now.astimezone(dt.UTC).date().isoformat()}"


def _seconds_until_midnight_utc(now: dt.datetime) -> int:
    tomorrow = (now.astimezone(dt.UTC) + dt.timedelta(days=1)).date()
    midnight = dt.datetime.combine(tomorrow, dt.time(0), tzinfo=dt.UTC)
    return max(1, int((midnight - now.astimezone(dt.UTC)).total_seconds()))


class DailyTokenCap:
    """Tracks token spend per UTC day and refuses questions past the cap.

    Args:
        store: A Redis client, or any object with get, incrby, and expire.
        cap: Maximum tokens allowed per UTC day.
    """

    def __init__(self, store: _Counter, cap: int) -> None:
        if cap < 1:
            raise ValueError("daily token cap must be positive")
        self._store = store
        self._cap = cap

    @property
    def cap(self) -> int:
        return self._cap

    def used(self, now: dt.datetime | None = None) -> int:
        raw = self._store.get(_today_key(now or dt.datetime.now(dt.UTC)))
        if raw is None:
            return 0
        return int(raw)

    def is_exhausted(self, now: dt.datetime | None = None) -> bool:
        """True when today's spend has reached the cap."""
        return self.used(now) >= self._cap

    def record(self, tokens: int, now: dt.datetime | None = None) -> int:
        """Add tokens spent by a question. Returns the new daily total."""
        current = now or dt.datetime.now(dt.UTC)
        key = _today_key(current)
        total = self._store.incrby(key, max(0, tokens))
        if total == max(0, tokens):
            # First write of the day: let the key expire at the next midnight.
            self._store.expire(key, _seconds_until_midnight_utc(current))
        return total
