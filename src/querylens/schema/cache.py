"""Cache rendered schemas in Redis, keyed by database name and fingerprint.

The fingerprint hashes structure only (names, types, nullability, keys), not
sample values, so the cache key changes exactly when the model would see a
different schema shape.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace

from querylens.schema.models import Schema


def fingerprint(schema: Schema) -> str:
    h = hashlib.sha256()
    for table in schema.tables:
        h.update(f"T:{table.name}\n".encode())
        for col in table.columns:
            h.update(f"C:{col.name}|{col.data_type}|{col.nullable}|{col.is_primary_key}\n".encode())
        for fk in table.foreign_keys:
            h.update(f"F:{fk.column}|{fk.referenced_table}|{fk.referenced_column}\n".encode())
    return h.hexdigest()


def with_fingerprint(schema: Schema) -> Schema:
    return replace(schema, fingerprint=fingerprint(schema))


def cache_key(database: str, schema: Schema) -> str:
    return f"querylens:schema:{database}:{fingerprint(schema)}"
