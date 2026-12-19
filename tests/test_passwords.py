import pytest

from querylens.auth.passwords import (
    WeakPassword,
    hash_password,
    needs_rehash,
    verify_password,
)


def test_hash_then_verify_round_trip() -> None:
    stored = hash_password("correct horse battery")
    assert verify_password(stored, "correct horse battery")


def test_wrong_password_is_rejected_without_raising() -> None:
    stored = hash_password("correct horse battery")
    assert verify_password(stored, "wrong password value") is False


def test_hash_is_salted() -> None:
    assert hash_password("same password here") != hash_password("same password here")


def test_hash_is_argon2id() -> None:
    assert hash_password("another long password").startswith("$argon2id$")


def test_short_password_is_refused() -> None:
    with pytest.raises(WeakPassword):
        hash_password("short")


def test_garbage_stored_hash_does_not_raise() -> None:
    assert verify_password("not-a-hash", "anything long enough") is False


def test_fresh_hash_does_not_need_rehash() -> None:
    assert needs_rehash(hash_password("fresh password value")) is False
