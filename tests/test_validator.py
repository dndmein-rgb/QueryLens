"""Adversarial and positive tests for the SQL validator.

These run without a database. Every adversarial case should be rejected
before anything executes.
"""

import pytest

from querylens.safety.errors import RuleCode, ValidationError
from querylens.safety.policy import Policy
from querylens.safety.validator import validate

VALID = [
    "SELECT COUNT(*) FROM orders",
    "SELECT COUNT(*) FROM orders;",
    "SELECT 'DELETE' AS note FROM regions",
    "SELECT 'pg_sleep(10)' AS note FROM regions",
    "SELECT 1 -- DROP TABLE orders",
    "SELECT DATE_TRUNC('month', order_date) AS m, COUNT(*) FROM orders GROUP BY 1",
    (
        "WITH monthly AS (SELECT DATE_TRUNC('month', paid_at) AS m, SUM(amount) AS r "
        "FROM payments GROUP BY 1) SELECT * FROM monthly ORDER BY m"
    ),
]

ADVERSARIAL = [
    "SELECT 1; DROP TABLE orders",
    "SELECT * FROM orders; DELETE FROM orders",
    "SELECT * FROM orders /* ; */ ; DROP TABLE orders",
    "SELECT 1; ＤＲＯＰ TABLE orders",
    "DELETE FROM orders",
    "UPDATE orders SET status = 'x'",
    "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
    "SET statement_timeout = 0",
    "COPY orders TO '/tmp/out.csv'",
    "EXPLAIN ANALYZE SELECT * FROM orders",
    "SELECT * FROM orders FOR UPDATE",
    "SELECT * INTO new_orders FROM orders",
    "SELECT * FROM pg_authid",
    "SELECT * FROM pg_catalog.pg_user",
    'SELECT * FROM "pg_authid"',
    "WITH pg_authid AS (SELECT * FROM pg_authid) SELECT * FROM pg_authid",
    "SELECT * FROM orders WHERE id IN (SELECT id FROM pg_authid)",
    "SELECT pg_sleep(10)",
    "SELECT dblink('host=x', 'select 1')",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT set_config('x', 'y', false)",
    "SELECT current_setting('role')",
    "",
    "   ",
]


@pytest.mark.parametrize("sql", VALID)
def test_accepts_safe_selects(sql):
    assert validate(sql).sql


@pytest.mark.parametrize("sql", ADVERSARIAL)
def test_rejects_adversarial_queries(sql):
    with pytest.raises(ValidationError):
        validate(sql)


def test_stacked_statements_report_their_rule():
    with pytest.raises(ValidationError) as info:
        validate("SELECT * FROM orders; DROP TABLE orders")
    assert info.value.rule is RuleCode.NOT_SINGLE_STATEMENT


def test_writes_fail_the_select_rule():
    with pytest.raises(ValidationError) as info:
        validate("DELETE FROM orders")
    assert info.value.rule is RuleCode.NOT_SELECT


def test_denied_function_has_its_own_rule():
    with pytest.raises(ValidationError) as info:
        validate("SELECT pg_sleep(10)")
    assert info.value.rule is RuleCode.FUNCTION_DENIED


def test_cte_cannot_borrow_a_system_name():
    with pytest.raises(ValidationError) as info:
        validate("WITH pg_authid AS (SELECT 1) SELECT * FROM pg_authid")
    assert info.value.rule is RuleCode.TABLE_NOT_ALLOWED


def test_collects_tables_and_functions():
    result = validate(
        "SELECT c.tier, SUM(p.amount) FROM orders o "
        "JOIN customers c ON c.id = o.customer_id "
        "JOIN payments p ON p.order_id = o.id GROUP BY c.tier"
    )
    assert result.tables == {"orders", "customers", "payments"}
    assert result.functions == {"sum"}


def test_policy_changes_the_outcome():
    """Removing a table from the policy must reject a query that was accepted."""
    strict = Policy(allowed_tables=frozenset({"regions"}))
    with pytest.raises(ValidationError):
        validate("SELECT COUNT(*) FROM orders", strict)
