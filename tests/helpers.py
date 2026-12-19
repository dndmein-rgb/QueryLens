from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from querylens.auth.tokens import issue_access_token

TEST_SECRET = "t" * 48


@contextmanager
def _no_db() -> Iterator[None]:
    raise AssertionError("auth database must not be used in this test")
    yield  # pragma: no cover


def auth_headers(secret: str = TEST_SECRET) -> dict[str, str]:
    """Bearer token for HTTP tests that hit protected routes."""
    token = issue_access_token(uuid4(), secret)
    return {"Authorization": f"Bearer {token}"}
