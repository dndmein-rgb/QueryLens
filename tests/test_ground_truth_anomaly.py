"""The answer key must name the anomaly the detector is expected to find."""

import json
from pathlib import Path

GROUND_TRUTH = Path("infra/seed/ground_truth.json")


def test_ground_truth_records_the_dip_month() -> None:
    truth = json.loads(GROUND_TRUTH.read_text())
    assert truth["revenue_dip"]["month"] == "2026-03"
    assert truth["revenue_dip"]["order_rate_multiplier"] < 1.0
