"""Attach a validated chart to a successful answer, or explain why it was skipped."""

from __future__ import annotations

from typing import Any

from querylens.charts.render_payload import to_payload
from querylens.charts.spec import ChartSpecError, parse_spec
from querylens.charts.validate import validate_spec


def chart_for(
    raw_spec: object | None,
    columns: list[str],
    rows: list[list[Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Return ``(payload, None)`` when the chart is valid, else ``(None, reason)``.

    Args:
        raw_spec: The ``chart`` object the model returned, or None.
        columns: Result column names.
        rows: Result rows.

    Returns:
        A payload dict and no reason, or no payload and the reason it was skipped.
        When the model proposed no chart, both are None.
    """
    if raw_spec is None:
        return None, None
    try:
        spec = parse_spec(raw_spec)
    except ChartSpecError as exc:
        return None, str(exc)

    decision = validate_spec(spec, columns, rows)
    if not decision.ok:
        return None, decision.reason
    return to_payload(spec, columns, rows), None
