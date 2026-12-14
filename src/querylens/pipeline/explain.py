"""Explain a validated query: which tables it reads, and which joins the schema proves.

Nothing here calls the model. Tables and joins come from the validated AST,
and evidence comes from the schema, so a confident model cannot talk the
explainer into a wrong join.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from querylens.safety.validator import ColumnRef, JoinCondition
from querylens.schema.models import Column, Schema

#: "declared": a foreign key in the schema links these columns.
#: "uncertain": the query may be right, but the schema does not prove it.
JoinConfidence = Literal["declared", "uncertain"]

#: Jaccard overlap of sampled values that suggests two columns are joinable.
#: It only annotates the reason for an uncertain join. It never upgrades confidence.
OVERLAP_THRESHOLD = 0.5


@dataclass(frozen=True)
class JoinCheck:
    """One join in the query, with the evidence for it.

    Attributes:
        left: The left side as ``table.column``, or ``unresolved``.
        right: The right side as ``table.column``, or ``unresolved``.
        confidence: Whether a declared foreign key backs the join.
        reason: A short justification a person can read.
    """

    left: str
    right: str
    confidence: JoinConfidence
    reason: str


@dataclass(frozen=True)
class Explanation:
    """What a user needs to check an answer without reading SQL.

    Attributes:
        tables: Base tables the query reads, sorted.
        assumptions: Interpretations the model reported.
        joins: One check per join condition in the query.
    """

    tables: tuple[str, ...]
    assumptions: tuple[str, ...]
    joins: tuple[JoinCheck, ...]

    @property
    def uncertain_joins(self) -> tuple[JoinCheck, ...]:
        """The joins the schema does not prove."""
        return tuple(j for j in self.joins if j.confidence == "uncertain")


def _label(ref: ColumnRef | None) -> str:
    return "unresolved" if ref is None else f"{ref.table}.{ref.column}"


def _find_column(schema: Schema, ref: ColumnRef) -> Column | None:
    for table in schema.tables:
        if table.name != ref.table:
            continue
        for column in table.columns:
            if column.name == ref.column:
                return column
    return None


def _has_declared_fk(schema: Schema, a: ColumnRef, b: ColumnRef) -> bool:
    """True when a foreign key links the two columns, in either direction."""
    pair = {a, b}
    for table in schema.tables:
        for fk in table.foreign_keys:
            child = ColumnRef(table=table.name, column=fk.column)
            parent = ColumnRef(table=fk.referenced_table, column=fk.referenced_column)
            if {child, parent} == pair:
                return True
    return False


def _overlap(a: Column, b: Column) -> float | None:
    """Jaccard overlap of sampled values, or None when either side was not sampled."""
    if not a.sample_values or not b.sample_values:
        return None
    left, right = set(a.sample_values), set(b.sample_values)
    return len(left & right) / len(left | right)


def check_join(condition: JoinCondition, schema: Schema | None) -> JoinCheck:
    """Decide whether one join is backed by the schema.

    Args:
        condition: A join extracted from the validated AST.
        schema: The structured schema, or None if it was not loaded.

    Returns:
        A `JoinCheck`. Anything not proven by a declared foreign key is uncertain.
    """
    left, right = condition.left, condition.right
    if left is None or right is None:
        return JoinCheck(
            _label(left),
            _label(right),
            "uncertain",
            "join is not a column = column equality on named tables",
        )
    if schema is None:
        return JoinCheck(
            _label(left), _label(right), "uncertain", "schema structure was not loaded"
        )
    if _has_declared_fk(schema, left, right):
        return JoinCheck(_label(left), _label(right), "declared", "matches a declared foreign key")

    left_col = _find_column(schema, left)
    right_col = _find_column(schema, right)
    if left_col is None or right_col is None:
        return JoinCheck(_label(left), _label(right), "uncertain", "column not found in schema")

    reason = "no declared foreign key links these columns"
    overlap = _overlap(left_col, right_col)
    if overlap is not None:
        reason += f"; sampled values overlap {overlap:.0%}"
    return JoinCheck(_label(left), _label(right), "uncertain", reason)


def build_explanation(
    tables: frozenset[str],
    joins: Sequence[JoinCondition],
    assumptions: Sequence[str],
    schema: Schema | None,
) -> Explanation:
    """Assemble the explanation for one executed query."""
    return Explanation(
        tables=tuple(sorted(tables)),
        assumptions=tuple(assumptions),
        joins=tuple(check_join(j, schema) for j in joins),
    )
