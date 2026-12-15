"""Shape a validated chart into the JSON the frontend draws.

Keeping this separate means the frontend never sees raw query rows for charts,
only the columns the spec named.
"""

from __future__ import annotations

from typing import Any

from querylens.charts.spec import BarSpec, LineSpec, PieSpec


def to_payload(
    spec: BarSpec | LineSpec | PieSpec,
    columns: list[str],
    rows: list[list[Any]],
) -> dict[str, Any]:
    """Build the chart payload the frontend consumes.

    Args:
        spec: A spec that has already passed `validate_spec`.
        columns: Result column names.
        rows: Result rows.

    Returns:
        A dict with ``type``, ``title``, ``x_key``, ``y_keys``, and ``data``.
    """
    index = {name: columns.index(name) for name in [spec.x, *spec.y]}
    data = [{name: row[index[name]] for name in [spec.x, *spec.y]} for row in rows]
    return {
        "type": spec.type,
        "title": spec.title,
        "x_key": spec.x,
        "y_keys": list(spec.y),
        "data": data,
    }
