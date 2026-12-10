"""Compare two result sets without caring about incidental differences.

Column order and aliases are ignored, because the model may arrange columns
differently while being correct. Row order is ignored unless the question
requires it. Numbers are compared to two decimal places.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

#: Decimal places compared. Two places suits currency and typical aggregates.
DECIMAL_PLACES = 2


def normalize_value(value: Any) -> Any:
    """Map a database value to a comparable form.

    Numbers become rounded floats so `Decimal("10.00")` and `10.0` match.
    Dates become ISO strings. Everything else becomes a string.

    Args:
        value: A single cell value.

    Returns:
        A hashable, comparable representation.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float | Decimal):
        return round(float(value), DECIMAL_PLACES)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return str(value)


def row_key(row: Sequence[Any]) -> tuple[Any, ...]:
    """Build an order-insensitive key for one row.

    Values are sorted by their representation, which removes column order.
    The sort is only for comparison, so the original order is not needed.

    Args:
        row: One row of values.

    Returns:
        A tuple usable as a dictionary key or in a `Counter`.
    """
    return tuple(sorted((normalize_value(v) for v in row), key=repr))


def results_match(
    expected: Sequence[Sequence[Any]],
    actual: Sequence[Sequence[Any]],
    *,
    ordered: bool = False,
) -> bool:
    """Decide whether two result sets are equivalent.

    Unordered comparison uses multisets, so duplicate rows count. Ordered
    comparison also requires the same row sequence.

    Args:
        expected: Rows from the reference query.
        actual: Rows from the generated query.
        ordered: Whether row order is part of the correct answer.

    Returns:
        True if the results are equivalent under these rules.
    """
    expected_keys = [row_key(r) for r in expected]
    actual_keys = [row_key(r) for r in actual]
    if len(expected_keys) != len(actual_keys):
        return False
    if ordered:
        return expected_keys == actual_keys
    return Counter(expected_keys) == Counter(actual_keys)
