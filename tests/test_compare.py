"""Tests for result comparison. These run without a database."""

import datetime as dt
from decimal import Decimal

from querylens.evals.compare import results_match


def test_column_order_is_ignored():
    assert results_match([(1, "a")], [("a", 1)])


def test_row_order_is_ignored_by_default():
    assert results_match([(1,), (2,)], [(2,), (1,)])


def test_row_order_matters_when_ordered():
    assert not results_match([(1,), (2,)], [(2,), (1,)], ordered=True)


def test_duplicate_rows_count():
    assert not results_match([(1,), (1,)], [(1,)])


def test_numbers_match_to_two_decimals():
    assert results_match([(Decimal("10.00"),)], [(10.004,)])
    assert not results_match([(10.00,)], [(10.01,)])


def test_decimal_and_float_compare_equal():
    assert results_match([(Decimal("2.50"),)], [(2.5,)])


def test_dates_compare_as_iso_strings():
    assert results_match([(dt.datetime(2026, 3, 1, 9, 30),)], [("2026-03-01T09:30:00",)])


def test_row_count_mismatch_fails():
    assert not results_match([(1,)], [(1,), (1,)])
