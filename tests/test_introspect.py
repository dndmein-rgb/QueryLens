from querylens.schema.introspect import introspect

SAMPLED = [("orders", "status"), ("payments", "method"), ("returns", "reason")]


def test_introspect_finds_all_tables(db_dsn):
    schema = introspect(db_dsn)
    names = {t.name for t in schema.tables}
    # Auth tables live in the same sample database in local/dev setups.
    assert names - {"users", "refresh_tokens", "registered_databases"} == {
        "regions",
        "categories",
        "suppliers",
        "products",
        "product_suppliers",
        "customers",
        "orders",
        "order_items",
        "payments",
        "returns",
    }


def test_foreign_keys_match_the_schema(db_dsn):
    orders = introspect(db_dsn).table("orders")
    refs = {(fk.column, fk.referenced_table, fk.referenced_column) for fk in orders.foreign_keys}
    assert refs == {
        ("customer_id", "customers", "id"),
        ("region_id", "regions", "id"),
    }


def test_primary_keys_are_flagged(db_dsn):
    orders = introspect(db_dsn).table("orders")
    assert orders.column("id").is_primary_key
    assert not orders.column("customer_id").is_primary_key


def test_samples_only_for_allowlisted_low_cardinality_columns(db_dsn):
    schema = introspect(db_dsn, sample_allowlist=SAMPLED)
    status = schema.table("orders").column("status")
    assert set(status.sample_values) == {"cancelled", "delivered", "pending", "shipped"}
    # Not on the allowlist, so never sampled, even though it is low-cardinality.
    assert schema.table("orders").column("channel").sample_values == ()


def test_high_cardinality_columns_are_not_sampled(db_dsn):
    schema = introspect(db_dsn, sample_allowlist=[("customers", "email")])
    assert schema.table("customers").column("email").sample_values == ()
