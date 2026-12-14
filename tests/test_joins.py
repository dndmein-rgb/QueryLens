"""Join extraction from the validated AST. Offline: no database is needed."""

from querylens.safety.validator import ColumnRef, JoinCondition, validate


def test_on_clause_equality_becomes_a_join_condition() -> None:
    result = validate("SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id")
    assert result.joins == (
        JoinCondition(ColumnRef("customers", "id"), ColumnRef("orders", "customer_id")),
    )


def test_multi_column_on_clause_yields_one_condition_per_equality() -> None:
    result = validate(
        "SELECT 1 FROM orders o JOIN customers c "
        "ON c.id = o.customer_id AND c.region_id = o.region_id"
    )
    assert len(result.joins) == 2


def test_unqualified_columns_are_unresolved() -> None:
    result = validate("SELECT 1 FROM orders JOIN customers ON id = customer_id")
    assert result.joins == (JoinCondition(None, None),)


def test_comma_join_has_no_condition() -> None:
    result = validate("SELECT 1 FROM orders, customers")
    assert result.joins == (JoinCondition(None, None),)


def test_using_clause_is_unresolved() -> None:
    result = validate("SELECT 1 FROM orders JOIN customers USING (id)")
    assert result.joins == (JoinCondition(None, None),)


def test_cte_alias_does_not_resolve_to_a_real_table() -> None:
    result = validate(
        "WITH m AS (SELECT id FROM orders) SELECT 1 FROM m JOIN customers c ON c.id = m.id"
    )
    assert result.joins == (JoinCondition(ColumnRef("customers", "id"), None),)


def test_clashing_alias_is_dropped_rather_than_guessed() -> None:
    result = validate("SELECT 1 FROM orders x JOIN customers x ON x.id = x.customer_id")
    assert result.joins == (JoinCondition(None, None),)


def test_query_without_joins_has_none() -> None:
    assert validate("SELECT COUNT(*) FROM orders").joins == ()
