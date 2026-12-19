"""Password hashing with Argon2id."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256

_hasher = PasswordHasher()


class WeakPassword(ValueError):
    """The password does not meet the length rules."""


def check_password_policy(password: str) -> None:
    """Enforce length bounds. The upper bound also caps the cost of hashing.

    Raises:
        WeakPassword: If the length is outside the allowed range.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPassword(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise WeakPassword(f"password must be at most {MAX_PASSWORD_LENGTH} characters")


def hash_password(password: str) -> str:
    """Return an Argon2id hash that embeds its own parameters and salt.

    Raises:
        WeakPassword: If the password fails the length policy.
    """
    check_password_policy(password)
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return True if the password matches. Never raises on a wrong or malformed hash."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the stored hash uses older Argon2 parameters."""
    return _hasher.check_needs_rehash(password_hash)
