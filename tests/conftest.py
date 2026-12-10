import os

import psycopg
import pytest

from querylens.config import DEFAULT_RO_DSN
from querylens.seed.generate import DEFAULT_DSN, generate, load


@pytest.fixture(scope="session")
def dataset():
    return generate(42)


@pytest.fixture(scope="session")
def db_dsn() -> str:
    dsn = os.environ.get("QUERYLENS_SAMPLE_DSN", DEFAULT_DSN)
    try:
        with psycopg.connect(dsn, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError as exc:
        pytest.skip(f"sample database not reachable: {exc}")
    # These tests truncate tables. Refuse to run them against anything but the sample DB.
    dbname = dsn.rsplit("/", 1)[-1]
    if "sample" not in dbname:
        pytest.fail(f"refusing destructive tests against database {dbname!r}")
    return dsn


@pytest.fixture(scope="session")
def seeded_db(db_dsn, dataset) -> str:
    """Load the deterministic seed once per session so query tests see real data."""
    load(db_dsn, dataset)
    return db_dsn


@pytest.fixture(scope="session")
def ro_dsn(seeded_db) -> str:
    """DSN for the read-only role. Depends on `seeded_db` so data is present."""
    dsn = os.environ.get("QUERYLENS_RO_DSN", DEFAULT_RO_DSN)
    try:
        with psycopg.connect(dsn, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError as exc:
        pytest.skip(f"read-only role not reachable: {exc}")
    return dsn
