import psycopg
from psycopg import sql

from querylens.seed.generate import load

EXPECTED_FOREIGN_KEYS = 12


def _count(conn: psycopg.Connection, query: sql.Composed | sql.SQL) -> int:
    """Run a query that returns a single integer, such as count(*)."""
    row = conn.execute(query).fetchone()
    if row is None:
        raise AssertionError("count query returned no rows")
    value: int = row[0]
    return value


def test_load_populates_every_table(db_dsn, dataset):
    load(db_dsn, dataset)
    with psycopg.connect(db_dsn) as conn:
        for table, rows in dataset.tables().items():
            count = _count(
                conn,
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)),
            )
            assert count == len(rows), table


def test_foreign_keys_are_declared(db_dsn):
    with psycopg.connect(db_dsn) as conn:
        count = _count(
            conn,
            sql.SQL(
                """
                SELECT count(*)
                FROM information_schema.table_constraints
                WHERE constraint_type = 'FOREIGN KEY' AND table_schema = 'public'
                """
            ),
        )
    assert count == EXPECTED_FOREIGN_KEYS
