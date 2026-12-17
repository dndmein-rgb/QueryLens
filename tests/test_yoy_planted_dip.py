"""Acceptance: the year-over-year detector flags the planted March 2026 dip."""

import datetime as dt

import pytest

from querylens.analysis.anomaly import detect_yoy_anomalies
from querylens.analysis.service import monthly_series
from querylens.config import Settings


@pytest.fixture
def settings(ro_dsn: str) -> Settings:
    return Settings(readonly_dsn=ro_dsn, databases={"sample": ro_dsn})


def test_planted_march_2026_dip_is_flagged(ro_dsn: str, settings: Settings) -> None:
    series = monthly_series(ro_dsn, settings, dt.date(2026, 7, 1))
    flagged = [a.label for a in detect_yoy_anomalies(series)]
    assert "2026-03" in flagged
