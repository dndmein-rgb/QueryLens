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
from sqlglot.expressions.core import Expression

from querylens.safety.errors import RuleCode, ValidationError
from querylens.safety.policy import ALLOWED_SCHEMAS, Policy

#: The SQL dialect used for parsing and for regenerating normalized SQL.
DIALECT = "postgres"

#: Prefixes reserved for system catalogs. A CTE may not borrow these names.
RESERVED_PREFIXES = ("pg_", "information_schema")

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

CLOCK_NODES: tuple[type, ...] = tuple(
    cls
    for name in ("CurrentDate", "CurrentTimestamp", "CurrentTime", "CurrentDatetime")
    if (cls := getattr(exp, name, None)) is not None
)

OPERATOR_NODES: tuple[type, ...] = tuple(
    cls
    for name in (
        "And",
        "Or",
        "Not",
        "EQ",
        "NEQ",
        "GT",
        "GTE",
        "LT",
        "LTE",
        "Is",
        "Like",
        "ILike",
        "Between",
        "In",
        "Exists",
    )
    if (cls := getattr(exp, name, None)) is not None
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


@dataclass(frozen=True)
class TableRef:
    """One table reference found in the AST.

    Attributes:
        name: Lowercase table name.
        schema: Lowercase schema qualifier, empty if unqualified.
        catalog: Lowercase catalog qualifier, empty if absent.
        is_cte: True if this reference resolves to a CTE visible at this point
            in the query. Only unqualified names can be CTE references.
    """

    name: str
    schema: str
    catalog: str
    is_cte: bool


def _child_expressions(value: object) -> list[Expression]:
    """Return the expression children held in one AST argument slot."""
    if isinstance(value, Expression):
        return [value]
    if isinstance(value, list):
        items = cast(list[object], value)
        return [item for item in items if isinstance(item, Expression)]
    return []


def _collect_table_refs(node: Expression, visible: frozenset[str]) -> list[TableRef]:
    """Walk the AST, tracking which CTE names are visible at each point.

    A CTE name is visible to a table reference when the reference is unqualified
    and the name was defined by a WITH clause that encloses the reference.
    """
    if isinstance(node, exp.Table):
        name = node.name.lower()
        schema = node.db.lower()
        catalog = node.catalog.lower()
        is_cte = not schema and not catalog and name in visible
        return [TableRef(name=name, schema=schema, catalog=catalog, is_cte=is_cte)]

    refs: list[TableRef] = []
    scope = visible

    with_clause = node.args.get("with")
    if isinstance(with_clause, exp.With):
        recursive = bool(with_clause.args.get("recursive"))
        for cte in with_clause.expressions:
            alias = cte.alias.lower()
            body_scope = (scope | {alias}) if recursive else scope
            refs.extend(_collect_table_refs(cte.this, body_scope))
            scope = scope | {alias}

    for key, value in node.args.items():
        if key == "with":
            continue
        for child in _child_expressions(value):
            refs.extend(_collect_table_refs(child, scope))
    return refs


def validate(sql_text: str, policy: Policy | None = None) -> ValidatedQuery:
    """Check that `sql_text` is one safe, read-only SELECT under `policy`.

    Checks run in this order: non-empty, parseable, exactly one statement,
    root is a SELECT (or UNION), no forbidden node anywhere, CTE names not
    reserved, every table reference allowed under scope-aware CTE resolution,
    every function allowed.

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

    forbidden = next(tree.find_all(*FORBIDDEN_NODES), None)
    if forbidden is not None:
        raise ValidationError(
            RuleCode.FORBIDDEN_NODE,
            f"{type(forbidden).__name__} is not allowed inside a query",
        )
    clock = next(tree.find_all(*CLOCK_NODES), None)
    if clock is not None:
        raise ValidationError(
            RuleCode.FUNCTION_DENIED,
            "clock functions are not allowed; use the reference date instead",
        )

    for cte in tree.find_all(exp.CTE):
        alias = cte.alias.lower()
        if alias.startswith(RESERVED_PREFIXES):
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"CTE name {alias!r} uses a reserved prefix",
            )

    tables: set[str] = set()
    for ref in _collect_table_refs(tree, frozenset()):
        if ref.catalog:
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"catalog {ref.catalog!r} is not allowed",
            )
        if ref.schema not in ALLOWED_SCHEMAS:
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"schema {ref.schema!r} is not allowed",
            )
        if ref.is_cte:
            continue
        if ref.name not in policy.allowed_tables:
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"table {ref.name!r} is not allowed",
            )
        tables.add(ref.name)

    functions: set[str] = set()
    for func in tree.find_all(exp.Func):
        if isinstance(func, OPERATOR_NODES):
            continue
        name = _function_name(func)
        if name in policy.denied_functions:
            raise ValidationError(RuleCode.FUNCTION_DENIED, f"function {name!r} is denied")
        if name not in policy.allowed_functions:
            raise ValidationError(
                RuleCode.FUNCTION_NOT_ALLOWED,
                f"function {name!r} is not on the allowlist",
            )
        functions.add(name)

    # The single trust boundary: every rule above has passed, and this is the
    # only place a ValidatedQuery is constructed from model output.
    return ValidatedQuery(
        sql=cast(LiteralString, tree.sql(dialect=DIALECT)),
        tables=frozenset(tables),
        functions=frozenset(functions),
    )


def _function_name(func: exp.Func) -> str:
    """Return a function's lowercase name, handling unknown functions.

    Args:
        func: A function node from the AST.

    Returns:
        The lowercase function name.
    """
    if isinstance(func, exp.Anonymous):
        return str(func.this).lower()
    return func.sql_name().lower()
