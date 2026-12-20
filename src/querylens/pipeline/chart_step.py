"""Attach a validated chart to a successful answer.

The model may propose a chart. When it does not, a deterministic fallback
infers one from the result shape. Both paths go through the same parse and
validation, so the safety rules are identical. A bar chart on a date axis is
routed to a line chart, so time order is shown.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Any

from querylens.charts.render_payload import to_payload
from querylens.charts.spec import BarSpec, ChartSpecError, LineSpec, parse_spec
from querylens.charts.validate import MAX_BAR_CATEGORIES, validate_spec

MAX_INFERRED_SERIES = 4


def _is_temporal(value: Any) -> bool:
    if isinstance(value, dt.date | dt.datetime):
        return True
    if isinstance(value, str) and len(value) >= 10:
        try:
            dt.date.fromisoformat(value[:10])
        except ValueError:
            return False
        return True
    return False


def _is_numeric(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float | Decimal):
        return True
    if isinstance(value, str):
        try:
            Decimal(value)
        except InvalidOperation:
            return False
        return True
    return False


def _column_values(columns: list[str], rows: list[list[Any]], name: str) -> list[Any]:
    index = columns.index(name)
    return [row[index] for row in rows]


def _temporal_columns(columns: list[str], rows: list[list[Any]]) -> set[str]:
    """Columns whose non-null values all look like dates."""
    found: set[str] = set()
    for name in columns:
        values = [v for v in _column_values(columns, rows, name) if v is not None]
        if values and all(_is_temporal(v) for v in values[:20]):
            found.add(name)
    return found


def infer_spec(
    columns: list[str],
    rows: list[list[Any]],
) -> LineSpec | BarSpec | None:
    """Infer a chart from the result shape, or return None when no chart fits."""
    if not rows or len(columns) < 2:
        return None

    kinds: dict[str, str] = {}
    for name in columns:
        values = [v for v in _column_values(columns, rows, name) if v is not None]
        if not values:
            continue
        if all(_is_temporal(v) for v in values[:20]):
            kinds[name] = "temporal"
        elif all(_is_numeric(v) for v in values[:20]):
            kinds[name] = "numeric"
        else:
            kinds[name] = "text"

    temporal = [c for c in columns if kinds.get(c) == "temporal"]
    numeric = [c for c in columns if kinds.get(c) == "numeric"]
    text = [c for c in columns if kinds.get(c) == "text"]

    if len(temporal) == 1 and numeric:
        return LineSpec(type="line", x=temporal[0], y=numeric[:MAX_INFERRED_SERIES], title="")

    if len(text) == 1 and len(numeric) >= 1 and not temporal:
        categories = {str(v) for v in _column_values(columns, rows, text[0])}
        if len(categories) <= MAX_BAR_CATEGORIES:
            return BarSpec(type="bar", x=text[0], y=numeric[:MAX_INFERRED_SERIES], title="")

    return None


def _route_temporal_bar(
    spec: BarSpec | LineSpec,
    columns: list[str],
    rows: list[list[Any]],
) -> BarSpec | LineSpec:
    """A bar chart on a date axis becomes a line chart, so time order shows."""
    if isinstance(spec, BarSpec) and spec.x in _temporal_columns(columns, rows):
        return LineSpec(type="line", x=spec.x, y=spec.y, title=spec.title)
    return spec


def chart_for(
    raw_spec: object | None,
    columns: list[str],
    rows: list[list[Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Return a validated chart payload, or ``(None, reason)``.

    The model's proposal wins when present. When it is absent, a spec is
    inferred from the result shape. Either way the spec is routed, parsed,
    and validated before a payload is built.
    """
    if raw_spec is not None:
        try:
            spec = parse_spec(raw_spec)
        except ChartSpecError as exc:
            return None, str(exc)
        source = "model"
    else:
        inferred = infer_spec(columns, rows)
        if inferred is None:
            return None, None
        spec = inferred
        source = "inferred"
    if isinstance(spec, (BarSpec, LineSpec)):
        spec = _route_temporal_bar(spec, columns, rows)

    decision = validate_spec(spec, columns, rows)
    if not decision.ok:
        return None, f"{source} chart rejected: {decision.reason}"
    return to_payload(spec, columns, rows), None
