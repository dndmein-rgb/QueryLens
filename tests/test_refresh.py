import uuid

import psycopg
import pytest

from querylens.auth.passwords import hash_password
from querylens.auth.refresh import InvalidRefresh, issue_login, revoke_family_for, rotate
from querylens.auth.users import create_user


@pytest.fixture
def conn(auth_dsn):
    with psycopg.connect(auth_dsn) as c:
        yield c
        c.rollback()


def _user(conn):
    return create_user(
        conn, f"test-{uuid.uuid4().hex}@example.com", hash_password("long enough pw")
    )


def test_rotation_issues_new_token_in_same_family(conn) -> None:
    user = _user(conn)
    first = issue_login(conn, user.id)
    rotated = rotate(conn, first.token)
    assert rotated.issued.token != first.token
    assert rotated.issued.family_id == first.family_id


def test_reuse_revokes_the_whole_family(conn) -> None:
    user = _user(conn)
    first = issue_login(conn, user.id)
    second = rotate(conn, first.token).issued
    with pytest.raises(InvalidRefresh):
        rotate(conn, first.token)
    with pytest.raises(InvalidRefresh):
        rotate(conn, second.token)


def test_logout_revokes_the_family(conn) -> None:
    user = _user(conn)
    issued = issue_login(conn, user.id)
    revoke_family_for(conn, issued.token)
    with pytest.raises(InvalidRefresh):
        rotate(conn, issued.token)


def test_unknown_token_is_rejected(conn) -> None:
    with pytest.raises(InvalidRefresh):
        rotate(conn, "not-a-real-token")
