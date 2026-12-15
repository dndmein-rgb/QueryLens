"""The chart spec: a small, closed set of shapes the model may request.

A spec is data, never code. Unknown fields and unknown chart types are
rejected at parse time, before any data is checked.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticValidationError

#: Longest label allowed in a spec. Guards against prompt-stuffed titles.
MAX_LABEL_LENGTH = 80


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(default="", max_length=MAX_LABEL_LENGTH)


class BarSpec(_Spec):
    """Compare values across categories.

    Attributes:
        type: Always ``"bar"``.
        x: The category column.
        y: One or more numeric columns to plot as bars.
    """

    type: Literal["bar"]
    x: str = Field(min_length=1)
    y: list[str] = Field(min_length=1, max_length=4)


class LineSpec(_Spec):
    """Show change over an ordered axis, usually time.

    Attributes:
        type: Always ``"line"``.
        x: The ordered column, usually a date or month.
        y: One or more numeric columns to plot as lines.
    """

    type: Literal["line"]
    x: str = Field(min_length=1)
    y: list[str] = Field(min_length=1, max_length=4)


class PieSpec(_Spec):
    """Show parts of a whole. Only sensible for a few categories.

    Attributes:
        type: Always ``"pie"``.
        x: The category column (the slice label).
        y: The single numeric column giving each slice's size.
    """

    type: Literal["pie"]
    x: str = Field(min_length=1)
    y: list[str] = Field(min_length=1, max_length=1)


ChartSpec = Annotated[BarSpec | LineSpec | PieSpec, Field(discriminator="chart_type")]

_ADAPTER_BASE = BarSpec  # anchor for type narrowing below


def parse_spec(payload: object) -> BarSpec | LineSpec | PieSpec:
    """Turn a decoded JSON value into a typed spec.

    Args:
        payload: The ``chart`` object from the model's reply.

    Returns:
        A typed spec.

    Raises:
        ChartSpecError: If the payload does not match one of the shapes.
    """
    if not isinstance(payload, dict):
        raise ChartSpecError("chart spec is not a JSON object")
    kind = payload.get("type")
    try:
        if kind == "bar":
            return BarSpec.model_validate(payload)
        if kind == "line":
            return LineSpec.model_validate(payload)
        if kind == "pie":
            return PieSpec.model_validate(payload)
    except PydanticValidationError as exc:
        raise ChartSpecError(
            f"chart spec failed schema validation: {exc.errors()[0]['msg']}"
        ) from exc
    raise ChartSpecError(f"unknown chart type {kind!r}")


class ChartSpecError(Exception):
    """The spec does not match any allowed shape."""
