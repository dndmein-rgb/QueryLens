"""Connection pools for the target databases, one pool per DSN.

Each checkout applies the read-only session options through the pool's
`configure` hook. Applying them once at connect time would not be enough:
a pooled connection can be reused, and the guarantee must hold on every use.

Neon and similar hosted databases close idle connections and may suspend
compute. The pool therefore validates connections before handing them out,
recycles them before the server drops them, enables TCP keepalives, and
retries a checkout once when the failure was a dropped connection.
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

# Recycle connections well before hosted databases drop them. Neon closes
# idle connections after a few minutes, so keep idle time short.
MAX_IDLE_SECONDS = 60
MAX_LIFETIME_SECONDS = 300
RECONNECT_TIMEOUT_SECONDS = 30

# TCP keepalives stop Windows and some networks from silently dropping
# an idle socket that the server still considers open.
CONNECT_KWARGS: dict[str, Any] = {
    "connect_timeout": 10,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}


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


def _is_connection_failure(exc: BaseException) -> bool:
    """True for errors that mean the socket died, not that the query was wrong."""
    if isinstance(exc, psycopg.OperationalError):
        return True
    if isinstance(exc, psycopg.InterfaceError):
        return True
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "consuming input failed",
            "could not receive data",
            "server closed the connection",
            "connection abort",
            "ssl syscall error",
            "connection already closed",
        )
    )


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

    def _build_pool(self, dsn: str) -> ConnectionPool[psycopg.Connection[Any]]:
        return ConnectionPool[psycopg.Connection[Any]](
            conninfo=dsn,
            min_size=self._min_size,
            max_size=self._max_size,
            timeout=self._timeout_s,
            max_idle=MAX_IDLE_SECONDS,
            max_lifetime=MAX_LIFETIME_SECONDS,
            reconnect_timeout=RECONNECT_TIMEOUT_SECONDS,
            check=ConnectionPool.check_connection,
            configure=_configure(self._policy),
            open=False,
            kwargs=CONNECT_KWARGS,
        )

    def pool_for(self, dsn: str) -> ConnectionPool[psycopg.Connection[Any]]:
        """Return the pool for a DSN, creating it on first use."""
        with self._lock:
            existing = self._pools.get(dsn)
            if existing is not None:
                return existing

        # Build and open outside the lock so other DSNs are not blocked,
        # and so connect failures become ExecutionError instead of raw
        # OperationalError bubbling out of the API.
        pool = self._build_pool(dsn)
        try:
            pool.open(wait=True, timeout=self._timeout_s)
        except (psycopg.OperationalError, TimeoutError, OSError) as exc:
            try:
                pool.close()
            except Exception:
                pass
            raise ExecutionError("database", f"database unavailable: {exc}") from exc

        with self._lock:
            # Another thread may have created the same pool first.
            existing = self._pools.get(dsn)
            if existing is not None:
                try:
                    pool.close()
                except Exception:
                    pass
                return existing
            self._pools[dsn] = pool
            return pool

    def _discard(self, dsn: str) -> None:
        """Drop a pool whose connections are unusable, so the next call rebuilds it."""
        with self._lock:
            pool = self._pools.pop(dsn, None)
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass

    @contextmanager
    def connection(self, dsn: str) -> Iterator[psycopg.Connection[Any]]:
        """Check out a read-only connection for the DSN.

        A dropped connection is retried once against a freshly built pool,
        which covers a Neon compute that was suspended or a socket the
        network closed while idle.

        Raises:
            ExecutionError: With category ``database`` if no connection can be
                obtained after the retry.
        """
        for attempt in (1, 2):
            pool = self.pool_for(dsn)
            try:
                with pool.connection() as conn:
                    yield conn
                return
            except psycopg.OperationalError as exc:
                if attempt == 2 or not _is_connection_failure(exc):
                    raise ExecutionError("database", f"database unavailable: {exc}") from exc
                self._discard(dsn)
            except psycopg.InterfaceError as exc:
                if attempt == 2 or not _is_connection_failure(exc):
                    raise ExecutionError("database", f"database unavailable: {exc}") from exc
                self._discard(dsn)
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
