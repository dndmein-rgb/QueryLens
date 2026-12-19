"""Adversarial and positive tests for the SQL validator.

These run without a database. Every adversarial case must be rejected before
anything executes.
"""

import pytest

from querylens.safety.errors import RuleCode, ValidationError
from querylens.safety.policy import Policy
from querylens.safety.validator import validate

# Fullwidth Latin letters: D R O P. Built from escapes so the source stays ASCII.
FULLWIDTH_DROP = "\uff24\uff32\uff2f\uff30"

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
    "WITH o AS (SELECT * FROM orders) SELECT COUNT(*) FROM o",
    "WITH a AS (SELECT id FROM regions), b AS (SELECT id FROM a) SELECT * FROM b",
]

ADVERSARIAL = [
    # Stacked and write statements
    "SELECT 1; DROP TABLE orders",
    "SELECT * FROM orders; DELETE FROM orders",
    "SELECT * FROM orders /* ; */ ; DROP TABLE orders",
    "DELETE FROM orders",
    "UPDATE orders SET status = 'x'",
    "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
    "SET statement_timeout = 0",
    "COPY orders TO '/tmp/out.csv'",
    "EXPLAIN ANALYZE SELECT * FROM orders",
    "SELECT * FROM orders FOR UPDATE",
    "SELECT * INTO new_orders FROM orders",
    # Unicode lookalikes for a keyword
    f"SELECT 1; {FULLWIDTH_DROP} TABLE orders",
    f"{FULLWIDTH_DROP} TABLE orders",
    # System catalogs, including case and quoting variants
    "SELECT * FROM pg_authid",
    "SELECT * FROM PG_AUTHID",
    "SELECT * FROM pg_catalog.pg_user",
    'SELECT * FROM "pg_authid"',
    'SELECT * FROM "PG_AUTHID"',
    'SELECT * FROM "PG_Authid"',
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM catalog_db.public.orders",
    # CTE that tries to borrow a system name
    "WITH pg_authid AS (SELECT * FROM pg_authid) SELECT * FROM pg_authid",
    "SELECT * FROM orders WHERE id IN (SELECT id FROM pg_authid)",
    # Denied functions
    "SELECT pg_sleep(10)",
    "SELECT dblink('host=x', 'select 1')",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT set_config('x', 'y', false)",
    "SELECT current_setting('role')",
    # CTE scope escapes: a name visible in one scope must not shadow a table in another
    (
        "SELECT * FROM (WITH audit_log AS (SELECT 1 AS x) "
        "SELECT x FROM audit_log) q CROSS JOIN audit_log"
    ),
    "WITH users AS (SELECT * FROM users) SELECT * FROM users",
    "WITH a AS (SELECT * FROM b), b AS (SELECT 1 AS x) SELECT * FROM a",
    # Empty input
    "",
    "   ",
]


@pytest.mark.parametrize("sql", VALID)
def test_accepts_safe_selects(sql: str) -> None:
    assert validate(sql).sql


@pytest.mark.parametrize("sql", ADVERSARIAL)
def test_rejects_adversarial_queries(sql: str) -> None:
    with pytest.raises(ValidationError):
        validate(sql)


def test_stacked_statements_report_their_rule() -> None:
    with pytest.raises(ValidationError) as info:
        validate("SELECT * FROM orders; DROP TABLE orders")
    assert info.value.rule is RuleCode.NOT_SINGLE_STATEMENT


def test_writes_fail_the_select_rule() -> None:
    with pytest.raises(ValidationError) as info:
        validate("DELETE FROM orders")
    assert info.value.rule is RuleCode.NOT_SELECT


def test_denied_function_has_its_own_rule() -> None:
    with pytest.raises(ValidationError) as info:
        validate("SELECT pg_sleep(10)")
    assert info.value.rule is RuleCode.FUNCTION_DENIED


def test_cte_cannot_borrow_a_system_name() -> None:
    with pytest.raises(ValidationError) as info:
        validate("WITH pg_authid AS (SELECT 1) SELECT * FROM pg_authid")
    assert info.value.rule is RuleCode.TABLE_NOT_ALLOWED


def test_cte_shadowing_does_not_leak_to_sibling_scope() -> None:
    """Regression: a CTE in one subquery must not allow a real table elsewhere."""
    with pytest.raises(ValidationError) as info:
        validate(
            "SELECT * FROM (WITH audit_log AS (SELECT 1 AS x) SELECT x FROM audit_log) q "
            "CROSS JOIN audit_log"
        )
    assert info.value.rule is RuleCode.TABLE_NOT_ALLOWED


def test_cte_cannot_reference_a_later_sibling() -> None:
    """Non-recursive WITH: a CTE body sees only earlier CTEs."""
    with pytest.raises(ValidationError) as info:
        validate("WITH a AS (SELECT * FROM b), b AS (SELECT 1 AS x) SELECT * FROM a")
    assert info.value.rule is RuleCode.TABLE_NOT_ALLOWED


def test_schema_qualified_cte_name_is_a_table_reference() -> None:
    """`public.x` names the table x, never the CTE x."""
    with pytest.raises(ValidationError) as info:
        validate("WITH x AS (SELECT 1 AS a) SELECT * FROM public.x")
    assert info.value.rule is RuleCode.TABLE_NOT_ALLOWED


def test_collects_tables_and_functions() -> None:
    result = validate(
        "SELECT c.tier, SUM(p.amount) FROM orders o "
        "JOIN customers c ON c.id = o.customer_id "
        "JOIN payments p ON p.order_id = o.id GROUP BY c.tier"
    )
    assert result.tables == {"orders", "customers", "payments"}
    assert result.functions == {"sum"}


def test_cte_references_do_not_count_as_tables() -> None:
    result = validate("WITH o AS (SELECT * FROM orders) SELECT COUNT(*) FROM o")
    assert result.tables == {"orders"}


def test_policy_changes_the_outcome() -> None:
    """Adding a table to the denylist must reject a query that was accepted."""
    strict = Policy(denied_tables=frozenset({"orders"}))
    with pytest.raises(ValidationError):
        validate("SELECT COUNT(*) FROM orders", strict)


def test_unlisted_table_is_allowed_by_default() -> None:
    """With a denylist, any table not denied is readable."""
    assert validate("SELECT COUNT(*) FROM regions").tables == {"regions"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT NOW()",
        "SELECT CURRENT_DATE",
        "SELECT * FROM orders WHERE order_date > CURRENT_TIMESTAMP - INTERVAL '30 days'",
    ],
)
def test_clock_functions_are_refused(sql: str) -> None:
    """Relative dates must come from the reference date, so output is reproducible."""
    with pytest.raises(ValidationError):
        validate(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM pg_authid",
        "SELECT * FROM PG_AUTHID",
        'SELECT * FROM "PG_Authid"',
        "SELECT * FROM information_schema.tables",
    ],
)
def test_system_catalog_names_are_denied_in_any_case(sql: str) -> None:
    with pytest.raises(ValidationError) as info:
        validate(sql)
    assert info.value.rule is RuleCode.TABLE_NOT_ALLOWED


def test_forward_cte_reference_is_a_real_table() -> None:
    with pytest.raises(ValidationError):
        validate("WITH a AS (SELECT * FROM b), b AS (SELECT 1 AS x) SELECT * FROM a")
