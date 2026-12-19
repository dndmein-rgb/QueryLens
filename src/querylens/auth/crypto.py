"""Symmetric encryption for database credentials at rest."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(Exception):
    """Credential encryption or decryption failed."""


def _fernet(key_material: str) -> Fernet:
    """Derive a Fernet key from an arbitrary secret string."""
    digest = hashlib.sha256(key_material.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str, key_material: str) -> str:
    if not key_material:
        raise CryptoError("encryption key is not configured")
    return _fernet(key_material).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str, key_material: str) -> str:
    if not key_material:
        raise CryptoError("encryption key is not configured")
    try:
        return _fernet(key_material).decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise CryptoError("could not decrypt credential") from exc
