"""Check a chart spec against the real result columns and rows.

The validator never renders anything. It returns a decision a person can read:
either the chart is safe to draw, or here is the first rule it broke.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from querylens.charts.spec import BarSpec, LineSpec, PieSpec

MAX_PIE_SLICES = 8
MAX_BAR_CATEGORIES = 50
MAX_LINE_POINTS = 500


@dataclass(frozen=True)
class ChartDecision:
    """The outcome of validating one spec.

    Attributes:
        ok: True if the chart may be drawn.
        reason: Empty when ok. Otherwise the first rule the spec broke.
    """

    ok: bool
    reason: str = ""

    @classmethod
    def accept(cls) -> ChartDecision:
        return cls(ok=True)

    @classmethod
    def reject(cls, reason: str) -> ChartDecision:
        return cls(ok=False, reason=reason)


def _is_numeric(value: Any) -> bool:
    if value is None:
        return True  # NULLs are allowed; they just do not plot
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return True
    if isinstance(value, str):
        try:
            float(value)
        except ValueError:
            return False
        return True
    return False


def _is_temporal(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, dt.date | dt.datetime):
        return True
    if isinstance(value, str):
        try:
            dt.date.fromisoformat(value[:10])
        except ValueError:
            return False
        return True
    return False


def _column_values(
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    name: str,
) -> list[Any] | None:
    try:
        index = list(columns).index(name)
    except ValueError:
        return None
    return [row[index] for row in rows]


def _has_numeric_column(values: list[Any]) -> bool:
    return any(v is not None for v in values)


def validate_spec(
    spec: BarSpec | LineSpec | PieSpec,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
) -> ChartDecision:
    """Decide whether a spec can be drawn from this result.

    Args:
        spec: A parsed chart spec.
        columns: Column names of the query result, in order.
        rows: The result rows.

    Returns:
        A `ChartDecision`. A rejected decision carries the first reason found.
    """
    if not rows:
        return ChartDecision.reject("the result has no rows to chart")

    all_columns = [spec.x, *spec.y]
    if len(set(all_columns)) != len(all_columns):
        return ChartDecision.reject("x and y columns must be distinct")

    for name in all_columns:
        if name not in columns:
            return ChartDecision.reject(f"column {name!r} is not in the result")

    x_values = _column_values(columns, rows, spec.x)
    if x_values is None:
        return ChartDecision.reject(f"column {spec.x!r} is not in the result")

    y_columns = {name: _column_values(columns, rows, name) for name in spec.y}
    for name, values in y_columns.items():
        if values is None or not _has_numeric_column(values):
            return ChartDecision.reject(f"y column {name!r} has no values")
        if not all(_is_numeric(v) for v in values):
            return ChartDecision.reject(f"y column {name!r} is not numeric")

    if isinstance(spec, PieSpec):
        return _check_pie(spec, y_columns[spec.y[0]] or [], len(rows))
    if isinstance(spec, BarSpec):
        return _check_bar(x_values)
    return _check_line(spec, x_values, len(rows))


def _check_pie(
    spec: PieSpec,
    y_values: list[Any],
    row_count: int,
) -> ChartDecision:
    if row_count > MAX_PIE_SLICES:
        return ChartDecision.reject(
            f"a pie chart allows at most {MAX_PIE_SLICES} slices, got {row_count}"
        )
    if any(v is not None and float(v) < 0 for v in y_values):
        return ChartDecision.reject("pie slices cannot be negative")
    return ChartDecision.accept()


def _check_bar(x_values: list[Any]) -> ChartDecision:
    if len(set(x_values)) > MAX_BAR_CATEGORIES:
        return ChartDecision.reject(f"a bar chart allows at most {MAX_BAR_CATEGORIES} categories")
    return ChartDecision.accept()


def _check_line(spec: LineSpec, x_values: list[Any], row_count: int) -> ChartDecision:
    if row_count > MAX_LINE_POINTS:
        return ChartDecision.reject(
            f"a line chart allows at most {MAX_LINE_POINTS} points, got {row_count}"
        )
    if not all(_is_temporal(v) or _is_numeric(v) for v in x_values):
        return ChartDecision.reject("a line chart needs an ordered x axis (date or number)")
    return ChartDecision.accept()
