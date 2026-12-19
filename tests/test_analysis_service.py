"""Summary grounding, source labels, and anchoring. Offline: no database is used."""

import datetime as dt
from collections.abc import Mapping
from decimal import Decimal

from querylens.analysis.anomaly import Anomaly
from querylens.analysis.contribution import Contribution
from querylens.analysis.runner import ComparisonResult
from querylens.analysis.service import (
    anchor_for,
    describe_anomalies,
    fallback_summary,
    summarize,
)
from querylens.llm import LLMError, LLMResponse, ScriptedLLM

NOTE = "Order data runs through 2026-06-30."

NORTH = Contribution(
    segment="North",
    previous=Decimal("5000"),
    current=Decimal("1000"),
    delta=Decimal("-4000"),
    share_of_change=Decimal("1.000"),
    pct_change=Decimal("-80.0"),
    small_base=False,
)


def _result(contributions: tuple[Contribution, ...] = (NORTH,)) -> ComparisonResult:
    return ComparisonResult(
        period_kind="month",
        current_label="2026-03",
        previous_label="2026-02",
        current_total=Decimal("1000"),
        previous_total=Decimal("5000"),
        total_delta=Decimal("-4000"),
        pct_change=Decimal("-80.0"),
        dimension="region",
        contributions=contributions,
        numbers=(Decimal("1000"), Decimal("5000"), Decimal("-4000"), Decimal("-80.0")),
    )


def _empty() -> ComparisonResult:
    return ComparisonResult(
        period_kind="month",
        current_label="2026-11",
        previous_label="2026-10",
        current_total=Decimal("0"),
        previous_total=Decimal("0"),
        total_delta=Decimal("0"),
        pct_change=None,
        dimension="region",
        contributions=(),
        numbers=(),
    )


class FailingLLM:
    def complete(
        self,
        system: str,
        user: str,
        metadata: Mapping[str, str | int] | None = None,
    ) -> LLMResponse:
        raise LLMError("provider down")


def test_grounded_model_summary_has_source_model() -> None:
    llm = ScriptedLLM(["Revenue fell 80.0% in 2026-03, mainly in North."])
    summary = summarize(llm, _result(), NOTE)
    assert summary.source == "model"


def test_ungrounded_summary_falls_back_as_unverified() -> None:
    llm = ScriptedLLM(["Revenue fell by 7,777."])
    summary = summarize(llm, _result(), NOTE)
    assert summary.source == "fallback_unverified"
    assert summary.text == fallback_summary(_result(), NOTE)
    assert len(llm.calls) == 2


def test_retry_prompt_names_the_problem() -> None:
    llm = ScriptedLLM(["Revenue fell by 7,777.", "Revenue fell 80.0% in 2026-03."])
    summary = summarize(llm, _result(), NOTE)
    assert summary.source == "model"
    assert "not in the facts" in llm.calls[1][1]


def test_provider_failure_has_its_own_source() -> None:
    summary = summarize(FailingLLM(), _result(), NOTE)
    assert summary.source == "fallback_provider"


def test_empty_comparison_never_calls_the_model() -> None:
    llm = ScriptedLLM(["should not be used"])
    summary = summarize(llm, _empty(), NOTE)
    assert summary.source == "fallback_empty"
    assert llm.calls == []
    assert "No revenue was recorded" in summary.text
    assert NOTE in summary.text


def test_anchor_stops_at_the_end_of_the_data() -> None:
    assert anchor_for(dt.date(2026, 12, 17), dt.date(2026, 6, 30)) == dt.date(2026, 7, 1)


def test_anchor_uses_today_when_it_is_earlier_than_the_data() -> None:
    assert anchor_for(dt.date(2026, 3, 1), dt.date(2026, 6, 30)) == dt.date(2026, 3, 1)


def test_anchor_falls_back_to_today_without_data() -> None:
    assert anchor_for(dt.date(2026, 3, 1), None) == dt.date(2026, 3, 1)


def test_anomaly_description_names_the_month_and_ratio() -> None:
    flagged = [
        Anomaly(
            index=2,
            label="2026-03",
            value=Decimal("0.40"),
            baseline=Decimal("1.30"),
            robust_z=Decimal("-4.2"),
        )
    ]
    text = describe_anomalies(flagged, checked=6)
    assert "2026-03" in text
    assert "40.0% of the same month last year" in text
    assert "robust z -4.2" in text


def test_anomaly_description_when_nothing_stands_out() -> None:
    assert "None stood out" in describe_anomalies([], checked=6)


def test_anomaly_description_refuses_too_little_history() -> None:
    assert "Not enough months" in describe_anomalies([], checked=2)
