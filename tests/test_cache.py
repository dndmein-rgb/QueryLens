"""Cache behavior tests. No Redis needed: an in-memory store stands in."""

from redis.typing import KeyT

from querylens.schema.cache import SchemaCache, cache_key, fingerprint
from querylens.schema.models import Column, Schema, Table
from querylens.schema.serialize import render_schema


class MemoryStore:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.writes = 0

    def get(self, name: KeyT) -> bytes | str | None:
        return self.data.get(str(name))

    def set(self, name: KeyT, value: str, ex: int | None = None) -> object:
        self.writes += 1
        self.data[str(name)] = value
        return True


def _schema(extra_column: bool = False) -> Schema:
    columns = [Column("id", "integer", nullable=False, is_primary_key=True)]
    if extra_column:
        columns.append(Column("note", "text", nullable=True))
    return Schema(tables=(Table(name="orders", columns=tuple(columns)),))


def test_second_call_is_served_from_cache() -> None:
    store = MemoryStore()
    cache = SchemaCache(store=store, database="sample")
    renders: list[int] = []

    def render(schema: Schema) -> str:
        renders.append(1)
        return render_schema(schema)

    first = cache.get_or_render(_schema(), render)
    second = cache.get_or_render(_schema(), render)

    assert first == second
    assert len(renders) == 1


def test_changing_a_column_invalidates_the_cache() -> None:
    store = MemoryStore()
    cache = SchemaCache(store=store, database="sample")

    cache.get_or_render(_schema(), render_schema)
    text = cache.get_or_render(_schema(extra_column=True), render_schema)

    assert "note text" in text
    assert store.writes == 2


def test_fingerprint_changes_with_structure() -> None:
    assert fingerprint(_schema()) != fingerprint(_schema(extra_column=True))


def test_keys_are_scoped_by_database() -> None:
    assert cache_key("sample", _schema()) != cache_key("other", _schema())
