from decimal import Decimal

from querylens.pipeline.chart_step import chart_for


def test_time_series_gets_a_line_chart_without_model_help():
    cols = ["month", "revenue"]
    rows = [["2025-01-01T00:00:00", "100.00"], ["2025-02-01T00:00:00", "120.50"]]
    payload, skipped = chart_for(None, cols, rows)
    assert payload is not None, f"no chart; skipped={skipped!r}"
    assert payload["type"] == "line"
    assert payload["x_key"] == "month"


def test_category_and_number_gets_a_bar_chart():
    cols = ["region", "orders"]
    rows = [["North", 10], ["South", 12]]
    payload, skipped = chart_for(None, cols, rows)
    assert payload is not None, f"no chart; skipped={skipped!r}"
    assert payload["type"] == "bar"


def test_single_value_gets_no_chart():
    payload, skipped = chart_for(None, ["n"], [[5]])
    assert payload is None and skipped is None


def test_model_spec_still_wins_when_present():
    cols = ["month", "revenue"]
    rows = [["2025-01-01", 1], ["2025-02-01", 2]]
    payload, skipped = chart_for({"type": "bar", "x": "month", "y": ["revenue"]}, cols, rows)
    assert payload is not None, f"no chart; skipped={skipped!r}"
    assert payload["type"] == "bar"


def test_invalid_model_spec_is_reported_as_model_rejection():
    payload, skipped = chart_for(
        {"type": "bar", "x": "nope", "y": ["revenue"]},
        ["month", "revenue"],
        [["a", 1]],
    )
    assert payload is None
    assert skipped is not None
    assert skipped.startswith("model chart rejected")


def test_decimal_values_are_numeric():
    cols = ["month", "revenue"]
    rows = [
        ["2025-01-01T00:00:00", Decimal("3020635.34")],
        ["2025-02-01T00:00:00", Decimal("2991422.53")],
    ]
    payload, skipped = chart_for(None, cols, rows)
    assert payload is not None, f"no chart; skipped={skipped!r}"
    assert payload["type"] == "line"


def test_model_bar_on_date_axis_becomes_line():
    cols = ["month", "revenue"]
    rows = [["2025-01-01T00:00:00", "100.00"], ["2025-02-01T00:00:00", "120.50"]]
    payload, skipped = chart_for({"type": "bar", "x": "month", "y": ["revenue"]}, cols, rows)
    assert payload is not None, f"no chart; skipped={skipped!r}"
    assert payload["type"] == "line"


def test_bar_on_category_axis_stays_bar():
    cols = ["region", "orders"]
    rows = [["North", 10], ["South", 12]]
    payload, _ = chart_for({"type": "bar", "x": "region", "y": ["orders"]}, cols, rows)
    assert payload is not None
    assert payload["type"] == "bar"
