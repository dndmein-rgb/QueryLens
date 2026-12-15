import pytest

from querylens.charts.spec import ChartSpecError, parse_spec
from querylens.charts.validate import MAX_PIE_SLICES, validate_spec

COLUMNS = ["month", "revenue", "region"]
ROWS = [["2025-01-01", "100.00", "North"], ["2025-02-01", "120.50", "South"]]


def test_valid_line_chart_is_accepted() -> None:
    spec = parse_spec({"type": "line", "x": "month", "y": ["revenue"]})
    assert validate_spec(spec, COLUMNS, ROWS).ok


def test_missing_column_is_rejected_with_reason() -> None:
    spec = parse_spec({"type": "bar", "x": "month", "y": ["profit"]})
    decision = validate_spec(spec, COLUMNS, ROWS)
    assert not decision.ok
    assert "profit" in decision.reason


def test_non_numeric_y_is_rejected() -> None:
    spec = parse_spec({"type": "bar", "x": "revenue", "y": ["region"]})
    assert not validate_spec(spec, COLUMNS, ROWS).ok


def test_pie_with_too_many_slices_is_rejected() -> None:
    rows = [[f"c{i}", str(i + 1), "x"] for i in range(MAX_PIE_SLICES + 1)]
    spec = parse_spec({"type": "pie", "x": "month", "y": ["revenue"]})
    assert not validate_spec(spec, COLUMNS, rows).ok


def test_unknown_type_fails_at_parse() -> None:
    with pytest.raises(ChartSpecError):
        parse_spec({"type": "scatter", "x": "a", "y": ["b"]})


def test_extra_fields_are_refused() -> None:
    with pytest.raises(ChartSpecError):
        parse_spec({"type": "bar", "x": "a", "y": ["b"], "code": "alert(1)"})


def test_empty_result_is_not_charted() -> None:
    spec = parse_spec({"type": "bar", "x": "month", "y": ["revenue"]})
    assert not validate_spec(spec, COLUMNS, []).ok
