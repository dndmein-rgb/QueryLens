"""Read a PostgreSQL schema through information_schema and pg_catalog.

Sampling is opt-in: only columns named in `sample_allowlist` are ever read
for values, and only when they have few distinct values. Everything else
stays out of the prompt.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager
from typing import Any

import psycopg
from psycopg import sql

from querylens.safety.policy import DENIED_TABLES
from querylens.schema.models import Column, ForeignKey, Schema, Table

# Maximum distinct values we will show for a sampled column.
MAX_SAMPLE_VALUES = 12

TABLES_SQL = """
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name
"""

COLUMNS_SQL = """
SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position
"""

PRIMARY_KEYS_SQL = """
SELECT tc.table_name, kcu.column_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
  ON tc.constraint_name = kcu.constraint_name
 AND tc.table_schema = kcu.table_schema
WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public'
"""

FOREIGN_KEYS_SQL = """
SELECT
    src.relname  AS table_name,
    sa.attname   AS column_name,
    dst.relname  AS referenced_table,
    da.attname   AS referenced_column
FROM pg_constraint c
JOIN pg_class src ON src.oid = c.conrelid
JOIN pg_class dst ON dst.oid = c.confrelid
JOIN pg_namespace n ON n.oid = src.relnamespace
JOIN pg_attribute sa ON sa.attrelid = c.conrelid AND sa.attnum = c.conkey[1]
JOIN pg_attribute da ON da.attrelid = c.confrelid AND da.attnum = c.confkey[1]
WHERE c.contype = 'f' AND n.nspname = 'public'
ORDER BY src.relname, sa.attname
"""

DISTINCT_COUNT_SQL = "SELECT count(DISTINCT {col}) FROM {tbl}"
DISTINCT_VALUES_SQL = "SELECT DISTINCT {col}::text FROM {tbl} ORDER BY 1 LIMIT %s"


class _Connector:
    """Wraps either a direct connection or a pooled one behind one call."""

    def __init__(self, dsn: str, pool_connection: Any | None) -> None:
        self._dsn = dsn
        self._pool_connection = pool_connection

    def open(self) -> AbstractContextManager[psycopg.Connection[Any]]:
        if self._pool_connection is not None:
            return self._pool_connection(self._dsn)
        return psycopg.connect(self._dsn)  # type: ignore[return-value]


def introspect(
    dsn: str,
    sample_allowlist: Iterable[tuple[str, str]] = (),
    pool_connection: Any | None = None,
) -> Schema:
    """Return the schema of the public namespace.

    Args:
        dsn: Connection string for the target database.
        sample_allowlist: (table, column) pairs that may be sampled.
        pool_connection: A callable ``dsn -> context manager`` yielding a pooled
            connection, typically ``PoolRegistry.connection``. When omitted, a
            direct connection is opened.

    Returns:
        The introspected `Schema`.
    """
    allowlist = set(sample_allowlist)
    connector = _Connector(dsn, pool_connection)

    with connector.open() as conn:
        table_names = [
            r[0] for r in conn.execute(TABLES_SQL).fetchall() if r[0] not in DENIED_TABLES
        ]

        pk_rows = conn.execute(PRIMARY_KEYS_SQL).fetchall()
        primary_keys = {(t, c) for t, c in pk_rows}

        fk_rows = conn.execute(FOREIGN_KEYS_SQL).fetchall()
        foreign_keys: dict[str, list[ForeignKey]] = {}
        for table, column, ref_table, ref_column in fk_rows:
            if table in DENIED_TABLES or ref_table in DENIED_TABLES:
                continue
            foreign_keys.setdefault(table, []).append(ForeignKey(column, ref_table, ref_column))

        columns_by_table: dict[str, list[Column]] = {}
        for table, column, data_type, is_nullable in conn.execute(COLUMNS_SQL).fetchall():
            samples: tuple[str, ...] = ()
            if table not in DENIED_TABLES and (table, column) in allowlist:
                samples = _sample_values(conn, table, column)
            columns_by_table.setdefault(table, []).append(
                Column(
                    name=column,
                    data_type=data_type,
                    nullable=is_nullable == "YES",
                    is_primary_key=(table, column) in primary_keys,
                    sample_values=samples,
                )
            )

    tables = tuple(
        Table(
            name=name,
            columns=tuple(columns_by_table.get(name, [])),
            foreign_keys=tuple(foreign_keys.get(name, [])),
        )
        for name in table_names
    )
    return Schema(tables=tables)


def _sample_values(conn: psycopg.Connection[Any], table: str, column: str) -> tuple[str, ...]:
    """Return distinct values only if the column is low-cardinality."""
    table_id = sql.Identifier(table)
    column_id = sql.Identifier(column)

    count_row = conn.execute(
        sql.SQL(DISTINCT_COUNT_SQL).format(col=column_id, tbl=table_id)
    ).fetchone()
    if count_row is None or count_row[0] > MAX_SAMPLE_VALUES:
        return ()

    rows = conn.execute(
        sql.SQL(DISTINCT_VALUES_SQL).format(col=column_id, tbl=table_id),
        (MAX_SAMPLE_VALUES,),
    ).fetchall()
    return tuple(str(r[0]) for r in rows)
