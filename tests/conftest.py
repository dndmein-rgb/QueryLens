import os

import psycopg
import pytest

from querylens.seed.generate import DEFAULT_DSN, generate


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
