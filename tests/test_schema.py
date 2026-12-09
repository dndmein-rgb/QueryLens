from querylens.schema.cache import fingerprint
from querylens.schema.models import Column, ForeignKey, Schema, Table
from querylens.schema.serialize import render_schema, render_table


def _orders_table() -> Table:
    return Table(
        name="orders",
        columns=(
            Column("id", "integer", nullable=False, is_primary_key=True),
            Column("customer_id", "integer", nullable=False),
            Column(
                "status",
                "text",
                nullable=False,
                sample_values=("cancelled", "delivered"),
            ),
        ),
        foreign_keys=(ForeignKey("customer_id", "customers", "id"),),
    )


def test_render_table_marks_keys_and_samples():
    text = render_table(_orders_table())
    assert "id int PK" in text
    assert "customer_id int -> customers.id" in text
    assert "status text in {cancelled, delivered}" in text


def test_render_schema_separates_tables():
    schema = Schema(tables=(_orders_table(), _orders_table()))
    assert render_schema(schema).count("orders\n") == 2


def test_fingerprint_changes_when_a_column_is_added():
    before = Schema(tables=(_orders_table(),))
    extra = Table(
        name="orders",
        columns=_orders_table().columns + (Column("note", "text", nullable=True),),
        foreign_keys=_orders_table().foreign_keys,
    )
    after = Schema(tables=(extra,))
    assert fingerprint(before) != fingerprint(after)


def test_fingerprint_ignores_sample_values():
    base = _orders_table()
    no_samples = Table(
        name=base.name,
        columns=tuple(
            Column(c.name, c.data_type, c.nullable, c.is_primary_key) for c in base.columns
        ),
        foreign_keys=base.foreign_keys,
    )
    assert fingerprint(Schema((base,))) == fingerprint(Schema((no_samples,)))
