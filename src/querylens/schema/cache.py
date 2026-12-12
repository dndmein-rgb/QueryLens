"""Cache rendered schema text in Redis, keyed by database name and structure.

The fingerprint hashes structure only (names, types, nullability, keys), not
sample values. The key changes exactly when the model would see a different
schema shape.

Tradeoff: introspection still runs on every question, so the cache saves the
rendering step, not the database round trips. Phase 2 adds a structure-only
introspection pass so the key can be computed without the full read.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from redis.typing import KeyT

from querylens.schema.models import Schema

#: One week. Structural changes invalidate by key, so the TTL only bounds memory.
DEFAULT_TTL_SECONDS = 7 * 24 * 3600


class TextStore(Protocol):
    """The subset of a Redis client that the cache uses. Tests supply an in-memory fake."""

    def get(self, name: KeyT) -> bytes | str | None: ...

    def set(self, name: KeyT, value: str, ex: int | None = None) -> object: ...


def fingerprint(schema: Schema) -> str:
    """Hash the structure of a schema. Sample values are deliberately excluded."""
    h = hashlib.sha256()
    for table in schema.tables:
        h.update(f"T:{table.name}\n".encode())
        for col in table.columns:
            h.update(f"C:{col.name}|{col.data_type}|{col.nullable}|{col.is_primary_key}\n".encode())
        for fk in table.foreign_keys:
            h.update(f"F:{fk.column}|{fk.referenced_table}|{fk.referenced_column}\n".encode())
    return h.hexdigest()


def cache_key(database: str, schema: Schema) -> str:
    """Build the Redis key for one database's schema shape."""
    return f"querylens:schema:{database}:{fingerprint(schema)}"


@dataclass(frozen=True)
class SchemaCache:
    """Read-through cache for rendered schema text.

    Attributes:
        store: Any object with `get` and `set`, such as a Redis client.
        database: The database id, part of every key.
        ttl_seconds: Expiry for each entry.
    """

    store: TextStore
    database: str
    ttl_seconds: int = DEFAULT_TTL_SECONDS

    def get_or_render(self, schema: Schema, render: Callable[[Schema], str]) -> str:
        key = cache_key(self.database, schema)
        raw = self.store.get(key)
        if raw is not None:
            return raw.decode() if isinstance(raw, bytes) else raw
        text = render(schema)
        self.store.set(key, text, ex=self.ttl_seconds)
        return text
