"""Parse generated SQL into an AST and decide whether it may run.

The validator never executes anything. It returns a `ValidatedQuery` with
normalized SQL and the tables and functions it uses, or raises
`ValidationError` naming the rule it broke.

Table and CTE resolution is checked explicitly against Postgres's rules,
rather than trusting a parser's scope resolution, because parsers are more
lenient than the database that will eventually run the query.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import LiteralString, cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.expressions.core import Expression

from querylens.safety.errors import RuleCode, ValidationError
from querylens.safety.policy import ALLOWED_SCHEMAS, DENIED_TABLE_PREFIXES, Policy

#: The SQL dialect used for parsing and for regenerating normalized SQL.
DIALECT = "postgres"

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

#: Structural nodes sqlglot represents as functions but Postgres treats as syntax.
#: `CASE WHEN ... END` parses as `If`. Their operands are still checked, because
#: validation walks every child node.
STRUCTURAL_NODES: tuple[type, ...] = tuple(
    cls for name in ("If",) if (cls := getattr(exp, name, None)) is not None
)


@dataclass(frozen=True)
class ColumnRef:
    """A column qualified by the real table it belongs to.

    Attributes:
        table: Lowercase base table name, never an alias.
        column: Lowercase column name.
    """

    table: str
    column: str


@dataclass(frozen=True)
class JoinCondition:
    """One equality used to join two tables.

    Both sides are None when the join cannot be reduced to column = column
    on named tables, for example a comma join, USING, or an unqualified column.
    The explainer flags these.
    """

    left: ColumnRef | None
    right: ColumnRef | None


@dataclass(frozen=True)
class ValidatedQuery:
    """A query that passed every rule.

    Attributes:
        sql: Normalized SQL regenerated from the AST. Execute this string, not
            the model's original text, so what runs is exactly what was checked.
        tables: Base table names the query references.
        functions: Function names the query calls.
        joins: Join conditions read from ON clauses and comma joins.
    """

    sql: LiteralString
    tables: frozenset[str]
    functions: frozenset[str]
    joins: tuple[JoinCondition, ...] = ()


@dataclass(frozen=True)
class TableRef:
    """A real (non-CTE) table reference found in the AST.

    Attributes:
        name: Lowercase table name.
        schema: Lowercase schema qualifier, empty if unqualified.
        catalog: Lowercase catalog qualifier, empty if absent.
    """

    name: str
    schema: str
    catalog: str


def _children(value: object) -> list[Expression]:
    """Return the expression children held in one AST argument slot."""
    if isinstance(value, Expression):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, Expression)]
    return []


def _cte_names(tree: Expression) -> set[str]:
    """Every CTE alias defined anywhere in the query, lowercase."""
    return {cte.alias.lower() for cte in tree.find_all(exp.CTE)}


def _check_cte_names(tree: Expression, policy: Policy) -> None:
    """A CTE may not reuse a protected name or borrow a system-catalog prefix.

    Without this, a CTE named after a denied table would hide that table from
    the table check, and a CTE named `pg_authid` would appear legitimate.
    """
    for cte in tree.find_all(exp.CTE):
        alias = cte.alias.lower()
        if alias in policy.denied_tables or alias.startswith(DENIED_TABLE_PREFIXES):
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"CTE name {alias!r} collides with a protected name",
            )


def _check_cte_order(tree: Expression) -> None:
    """A non-recursive WITH may reference only the CTEs defined before it.

    Postgres rejects a forward reference. The parser may resolve it silently,
    so this check enforces the database's rule itself.
    """
    for with_clause in tree.find_all(exp.With):
        ctes = list(with_clause.expressions)
        names = [cte.alias.lower() for cte in ctes]
        recursive = bool(with_clause.args.get("recursive"))
        for index, cte in enumerate(ctes):
            allowed_later = set(names[index + 1 :])
            if recursive:
                # A recursive CTE may reference itself, but not a later sibling.
                allowed_later.discard(names[index])
            for table in cte.this.find_all(exp.Table):
                if table.db or table.catalog:
                    continue
                if table.name.lower() in allowed_later:
                    raise ValidationError(
                        RuleCode.TABLE_NOT_ALLOWED,
                        f"CTE {names[index]!r} references {table.name.lower()!r}, "
                        "which is defined after it",
                    )


def _check_qualified_names(tree: Expression) -> None:
    """A schema-qualified name always refers to a real table, never a CTE.

    If a qualified name shares its name with a CTE, the query is refused
    rather than resolved, because the intent is ambiguous.
    """
    ctes = _cte_names(tree)
    for table in tree.find_all(exp.Table):
        if (table.db or table.catalog) and table.name.lower() in ctes:
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"qualified name {table.sql()!r} is ambiguous with a CTE of the same name",
            )


def _collect_table_refs(tree: Expression) -> list[TableRef]:
    """Every table reference that is not an unqualified CTE name.

    An unqualified name is a CTE reference only if some CTE in the query has
    that name. The stricter checks above have already rejected the cases where
    this shortcut would be wrong, so a name-based test is safe here.
    """
    ctes = _cte_names(tree)
    refs: list[TableRef] = []
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        schema = table.db.lower()
        catalog = table.catalog.lower()
        if not schema and not catalog and name in ctes:
            continue
        refs.append(TableRef(name=name, schema=schema, catalog=catalog))
    return refs


def _extract_joins(tree: Expression) -> tuple[JoinCondition, ...]:
    """Read every join in the query. Joins with no usable equality become (None, None)."""
    aliases = _alias_map(tree)
    joins: list[JoinCondition] = []
    for join in tree.find_all(exp.Join):
        on = join.args.get("on")
        pairs: list[JoinCondition] = []
        if isinstance(on, Expression):
            for eq in on.find_all(exp.EQ):
                if isinstance(eq.left, exp.Column) and isinstance(eq.right, exp.Column):
                    pairs.append(
                        JoinCondition(
                            left=_resolve_column(eq.left, aliases),
                            right=_resolve_column(eq.right, aliases),
                        )
                    )
        if pairs:
            joins.extend(pairs)
        else:
            joins.append(JoinCondition(left=None, right=None))
    return tuple(joins)


def _alias_map(tree: Expression) -> dict[str, str]:
    """Map each alias, or bare table name, to its real table.

    A name that two different tables claim is dropped, so any column qualified
    with it resolves to nothing rather than to the wrong table.
    """
    cte_names = _cte_names(tree)
    mapping: dict[str, str] = {}
    clashes: set[str] = set()
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if name in cte_names and not table.db and not table.catalog:
            continue
        key = table.alias_or_name.lower()
        if key in mapping and mapping[key] != name:
            clashes.add(key)
        mapping[key] = name
    for key in clashes:
        del mapping[key]
    return mapping


def _resolve_column(column: exp.Column, aliases: dict[str, str]) -> ColumnRef | None:
    """Turn a qualified column into a ColumnRef, or None if it cannot be attributed."""
    qualifier = column.table.lower()
    if not qualifier:
        return None
    table = aliases.get(qualifier)
    if table is None:
        return None
    return ColumnRef(table=table, column=column.name.lower())


def _function_name(func: exp.Func) -> str:
    """Return a function's lowercase name, handling unknown functions."""
    if isinstance(func, exp.Anonymous):
        return str(func.this).lower()
    return func.sql_name().lower()


def validate(sql_text: str, policy: Policy | None = None) -> ValidatedQuery:
    """Check that `sql_text` is one safe, read-only SELECT under `policy`.

    Checks run in this order: non-empty, parseable, exactly one statement,
    root is a SELECT (or UNION), no forbidden node anywhere, no clock
    functions, CTE names not protected, CTE order valid, qualified names not
    ambiguous with CTEs, every table reference allowed, every function allowed.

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

    statements = [statement for statement in parsed if statement is not None]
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

    if next(tree.find_all(*CLOCK_NODES), None) is not None:
        raise ValidationError(
            RuleCode.FUNCTION_DENIED,
            "clock functions are not allowed; use the reference date instead",
        )

    _check_cte_names(tree, policy)
    _check_cte_order(tree)
    _check_qualified_names(tree)

    tables: set[str] = set()
    for ref in _collect_table_refs(tree):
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
        if ref.name.startswith(DENIED_TABLE_PREFIXES) or ref.name in policy.denied_tables:
            raise ValidationError(
                RuleCode.TABLE_NOT_ALLOWED,
                f"table {ref.name!r} is not allowed",
            )
        tables.add(ref.name)

    functions: set[str] = set()
    for func in tree.find_all(exp.Func):
        if isinstance(func, OPERATOR_NODES + STRUCTURAL_NODES):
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
        joins=_extract_joins(tree),
    )
