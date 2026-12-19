"""Connection pools for the target databases, one pool per DSN.

Each checkout applies the read-only session options through the pool's
`configure` hook. Applying them once at connect time would not be enough:
a pooled connection can be reused, and the guarantee must hold on every use.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool

from querylens.safety.errors import ExecutionError
from querylens.safety.policy import Policy

SESSION_SQL_TEMPLATE = (
    "SET default_transaction_read_only = on; "
    "SET statement_timeout = {statement}; "
    "SET idle_in_transaction_session_timeout = {idle}"
)


def _configure(policy: Policy) -> Callable[[psycopg.Connection[Any]], None]:
    """Return a pool `configure` hook that sets the read-only session on every connection."""
    sql = SESSION_SQL_TEMPLATE.format(
        statement=policy.statement_timeout_ms,
        idle=policy.idle_timeout_ms,
    )

    def configure(conn: psycopg.Connection[Any]) -> None:
        conn.execute(sql)  # type: ignore[arg-type]
        conn.commit()

    return configure


class PoolRegistry:
    """Owns one connection pool per DSN. Thread-safe to create and fetch pools.

    Args:
        policy: Limits applied to every session in every pool.
        min_size: Connections kept open when idle.
        max_size: Upper bound on connections per pool.
        timeout_s: Seconds to wait for a free connection before failing.
    """

    def __init__(
        self,
        policy: Policy,
        min_size: int = 1,
        max_size: int = 5,
        timeout_s: float = 5.0,
    ) -> None:
        self._policy = policy
        self._min_size = min_size
        self._max_size = max_size
        self._timeout_s = timeout_s
        self._pools: dict[str, ConnectionPool[psycopg.Connection[Any]]] = {}
        self._lock = threading.Lock()

    def pool_for(self, dsn: str) -> ConnectionPool[psycopg.Connection[Any]]:
        """Return the pool for a DSN, creating it on first use."""
        with self._lock:
            pool = self._pools.get(dsn)
            if pool is None:
                pool = ConnectionPool[psycopg.Connection[Any]](
                    conninfo=dsn,
                    min_size=self._min_size,
                    max_size=self._max_size,
                    timeout=self._timeout_s,
                    configure=_configure(self._policy),
                    open=False,
                    kwargs={"connect_timeout": 5},
                )
                pool.open()
                self._pools[dsn] = pool

            return pool

    @contextmanager
    def connection(self, dsn: str) -> Iterator[psycopg.Connection[Any]]:
        """Check out a read-only connection for the DSN.

        Raises:
            ExecutionError: With category ``database`` if no connection can be
                obtained within the timeout.
        """
        pool = self.pool_for(dsn)
        try:
            with pool.connection() as conn:
                yield conn
        except psycopg.OperationalError as exc:
            raise ExecutionError("database", f"database unavailable: {exc}") from exc
        except TimeoutError as exc:
            raise ExecutionError("database", "no database connection available") from exc

    def close(self) -> None:
        """Close every pool. Call once on application shutdown."""
        with self._lock:
            for pool in self._pools.values():
                pool.close()
            self._pools.clear()


#: Module-level registry used by the executor when a caller does not pass one.
#: The API replaces it at startup with a registry built from settings.
_default: PoolRegistry | None = None


def set_default_registry(registry: PoolRegistry | None) -> None:
    global _default
    _default = registry


def default_registry() -> PoolRegistry | None:
    return _default
