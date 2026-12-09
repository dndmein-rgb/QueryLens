"""Render a Schema as compact text for LLM prompts.

Format, one table per block:

    orders
      id integer PK
      customer_id integer -> customers.id
      status text in {cancelled, delivered, pending, shipped}
"""

from __future__ import annotations

from querylens.schema.models import Schema, Table


def render_table(table: Table) -> str:
    fk_by_column = {fk.column: fk for fk in table.foreign_keys}
    lines = [table.name]
    for col in table.columns:
        parts = [col.name, _short_type(col.data_type)]
        if col.is_primary_key:
            parts.append("PK")
        fk = fk_by_column.get(col.name)
        if fk:
            parts.append(f"-> {fk.referenced_table}.{fk.referenced_column}")
        if col.sample_values:
            parts.append("in {" + ", ".join(col.sample_values) + "}")
        lines.append("  " + " ".join(parts))
    return "\n".join(lines)


def render_schema(schema: Schema) -> str:
    return "\n\n".join(render_table(t) for t in schema.tables)


_TYPE_SHORT = {
    "integer": "int",
    "bigint": "bigint",
    "text": "text",
    "boolean": "bool",
    "date": "date",
    "timestamp without time zone": "timestamp",
    "numeric": "numeric",
}


def _short_type(data_type: str) -> str:
    return _TYPE_SHORT.get(data_type, data_type)
