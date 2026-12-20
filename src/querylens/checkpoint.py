"""Postgres checkpointer for the pipeline (Milestone 14).

The checkpoint store lives in its own database, separate from the data
database, as the roadmap requires. A worker that restarts mid-question can
resume from the last completed node, using the same thread id.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class CheckpointStore:
    """Owns the connection pool and the saver. Create once per process.

    Args:
        dsn: Connection string for the checkpoint database.
        min_size: Connections kept open when idle.
        max_size: Upper bound on connections.
    """

    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 4) -> None:
        self._pool: ConnectionPool[Any] = ConnectionPool(
            conninfo=dsn,
            min_size=min_size,
            max_size=max_size,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
        )
        self._pool.open()
        with self._pool.connection() as conn:
            PostgresSaver(conn).setup()
        self.saver = PostgresSaver(self._pool)

    def close(self) -> None:
        self._pool.close()
