import datetime as dt

from querylens.analysis.templates import build_monthly_revenue_sql
from querylens.safety.validator import validate


def test_monthly_revenue_template_passes_the_validator() -> None:
    result = validate(build_monthly_revenue_sql(dt.date(2026, 7, 1)))
    assert result.tables <= {"payments", "orders"}


def test_partial_current_month_is_excluded() -> None:
    sql = build_monthly_revenue_sql(dt.date(2026, 7, 15))
    assert "'2026-07-01'" in sql
    assert "'2026-07-15'" not in sql


def test_cancelled_orders_are_excluded() -> None:
    assert "cancelled" in build_monthly_revenue_sql(dt.date(2026, 7, 1))
