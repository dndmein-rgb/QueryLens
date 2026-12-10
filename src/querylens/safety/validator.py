"""Parse generated SQL into an AST and decide whether it may run.

The validator never executes anything. It returns a `ValidatedQuery` with
normalized SQL and the tables and functions it uses, or raises
`ValidationError` naming the rule it broke.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import LiteralString, cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from querylens.safety.errors import RuleCode, ValidationError
from querylens.safety.policy import ALLOWED_SCHEMAS, Policy

#: The SQL dialect used for parsing and for regenerating normalized SQL.
DIALECT = "postgres"

#: Prefixes reserved for system catalogs. A CTE may not borrow these names,
#: because references to a CTE skip the table allowlist.
RESERVED_PREFIXES = ("pg_", "information_schema")

#: Expression classes that must never appear anywhere in a query. A class that
#: does not exist in the installed sqlglot version is skipped, not an error.
_FORBIDDEN_NODE_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "Command",
    "Set",
    "Transaction",
    "Commit",
    "Rollback",
    "Into",
    "Lock",
    "Copy",
    "Describe",
)
FORBIDDEN_NODES: tuple[type, ...] = tuple(
    cls for name in _FORBIDDEN_NODE_NAMES if (cls := getattr(exp, name, None)) is not None
)


@dataclass(frozen=True)
class ValidatedQuery:
    """A query that passed every rule.

    Attributes:
        sql: Normalized SQL regenerated from the AST. Execute this string, not
            the model's original text, so what runs is exactly what was checked.
        tables: Table names the query references.
        functions: Function names the query calls.
    """

    sql: LiteralString
    tables: frozenset[str]
    functions: frozenset[str]


def validate(sql_text: str, policy: Policy | None = None) -> ValidatedQuery:
    """Check that `sql_text` is one safe, read-only SELECT under `policy`.

    Checks run in this order: non-empty, parseable, exactly one statement,
    root is a SELECT (or UNION of SELECTs), no forbidden node anywhere, CTE
    names not reserved, every table allowed, every function allowed.

    Args:
        sql_text: The SQL string produced by the model.
        policy: The rules to enforce. Defaults to `Policy()`.

    Returns:
        A `ValidatedQuery` whose `sql` is safe to execute.

    Raises:
        ValidationError: If any rule is broken. The `rule` attribute says which.
    """
    policy = policy or Policy()

    if not sql_text or not sql_text.strip():
        raise ValidationError(RuleCode.EMPTY, "query is empty")

    try:
        parsed = sqlglot.parse(sql_text, read=DIALECT)
    except (ParseError, TokenError) as exc:
        raise ValidationError(RuleCode.PARSE_ERROR, f"could not parse SQL: {exc}") from exc

    # A trailing semicolon can produce a None entry, so filter those out first.
    statements = [s for s in parsed if s is not None]
    if len(statements) != 1:
        raise ValidationError(
            RuleCode.NOT_SINGLE_STATEMENT,
            f"expected exactly one statement, found {len(statements)}",
        )
    tree = statements[0]

    if not isinstance(tree, exp.Select | exp.Union):
        raise ValidationError(
            RuleCode.NOT_SELECT,
            f"only SELECT queries are allowed, found {type(tree).__name__}",
        )

    # find_all walks every node, including those nested inside CTEs and subqueries.
    forbidden = next(tree.find_all(*FORBIDDEN_NODES), None)
    if forbidden is not None:
        raise ValidationError(
            RuleCode.FORBIDDEN_NODE,
            f"{type(forbidden).__name__} is not allowed inside a query",
        )

    cte_names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.alias.lower()
        if alias.startswith(RESERVED_PREFIXES):
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"CTE name {alias!r} uses a reserved prefix",
            )
        cte_names.add(alias)

    tables: set[str] = set()
    for ref in tree.find_all(exp.Table):
        name = ref.name.lower()
        schema = ref.db.lower()
        if schema not in ALLOWED_SCHEMAS:
            raise ValidationError(RuleCode.TABLE_NOT_ALLOWED, f"schema {schema!r} is not allowed")
        # An unqualified name that matches a CTE in this query is a CTE reference.
        if not schema and name in cte_names:
            continue
        if name not in policy.allowed_tables:
            raise ValidationError(RuleCode.TABLE_NOT_ALLOWED, f"table {name!r} is not allowed")
        tables.add(name)

    functions: set[str] = set()
    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if name in policy.denied_functions:
            raise ValidationError(RuleCode.FUNCTION_DENIED, f"function {name!r} is denied")
        if name not in policy.allowed_functions:
            raise ValidationError(
                RuleCode.FUNCTION_NOT_ALLOWED,
                f"function {name!r} is not on the allowlist",
            )
        functions.add(name)

    # The single trust boundary. `tree.sql()` returns a runtime str, but every
    # rule above has passed, and the only way to obtain a ValidatedQuery is
    # through this function. That is the proof behind the cast.
    return ValidatedQuery(
        sql=cast(LiteralString, tree.sql(dialect=DIALECT)),
        tables=frozenset(tables),
        functions=frozenset(functions),
    )


def _function_name(func: exp.Func) -> str:
    """Return a function's lowercase name, handling unknown functions.

    sqlglot represents known functions as typed classes (`exp.Sum`) and unknown
    ones as `exp.Anonymous`, which stores the name in `this`.

    Args:
        func: A function node from the AST.

    Returns:
        The lowercase function name, such as ``"sum"`` or ``"pg_sleep"``.
    """
    if isinstance(func, exp.Anonymous):
        return str(func.this).lower()
    return func.sql_name().lower()
