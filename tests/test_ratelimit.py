"""Tests for login rate limiting and access-token denylisting. No network needed."""

import datetime as dt

import fakeredis

from querylens.auth.denylist import Denylist
from querylens.auth.ratelimit import MAX_FAILURES_PER_EMAIL, LoginLimiter


def _store() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(decode_responses=True)


def test_limiter_locks_after_threshold() -> None:
    limiter = LoginLimiter(_store())
    for _ in range(MAX_FAILURES_PER_EMAIL):
        assert not limiter.is_locked("a@example.com", "1.2.3.4")
        limiter.record_failure("a@example.com", "1.2.3.4")
    assert limiter.is_locked("a@example.com", "1.2.3.4")


def test_successful_login_clears_the_email_counter() -> None:
    limiter = LoginLimiter(_store())
    for _ in range(MAX_FAILURES_PER_EMAIL):
        limiter.record_failure("a@example.com", "1.2.3.4")
    limiter.reset_email("a@example.com")
    assert not limiter.is_locked("a@example.com", "9.9.9.9")


def test_denylist_entry_expires_with_the_token() -> None:
    store = _store()
    deny = Denylist(store)
    now = dt.datetime.now(dt.UTC)
    deny.revoke("abc", now + dt.timedelta(minutes=5), now=now)
    assert deny.is_revoked("abc")
    assert 0 < store.ttl("querylens:denylist:abc") <= 300


def test_expired_token_is_not_denylisted() -> None:
    store = _store()
    deny = Denylist(store)
    now = dt.datetime.now(dt.UTC)
    deny.revoke("old", now - dt.timedelta(minutes=1), now=now)
    assert not deny.is_revoked("old")
