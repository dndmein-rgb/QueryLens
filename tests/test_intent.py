import pytest

from querylens.analysis.intent import detect_intent


@pytest.mark.parametrize(
    "question",
    [
        "Why did revenue drop last month?",
        "Compare revenue by region for this quarter",
        "How did revenue change versus last year?",
        "Revenue fell in March, why?",
    ],
)
def test_comparison_questions_are_detected(question: str) -> None:
    assert detect_intent(question).kind == "compare"


@pytest.mark.parametrize(
    "question",
    [
        "Were there any unusual months in revenue?",
        "Any revenue spikes I should know about?",
    ],
)
def test_anomaly_questions_are_detected(question: str) -> None:
    assert detect_intent(question).kind == "anomaly"


@pytest.mark.parametrize(
    "question",
    [
        "How many orders were cancelled in 2025?",
        "What was revenue by month in 2025?",
        "Break down cancelled orders by channel",
    ],
)
def test_ordinary_questions_pass_through(question: str) -> None:
    assert detect_intent(question).kind == "none"


def test_dimension_is_read_from_the_question() -> None:
    assert detect_intent("Why did revenue drop by category last month?").dimension == "category"
    assert detect_intent("Why did revenue drop by customer tier?").dimension == "customer_tier"


def test_default_dimension_is_region() -> None:
    assert detect_intent("Why did revenue drop?").dimension == "region"


def test_last_month_compares_the_last_complete_period() -> None:
    intent = detect_intent("Why did revenue drop last month?")
    assert intent.period == "month"
    assert intent.offset == 1


def test_this_month_uses_the_current_period() -> None:
    assert detect_intent("Why did revenue drop this month?").offset == 0


def test_quarter_wording_selects_quarters() -> None:
    assert detect_intent("Why did revenue fall this quarter?").period == "quarter"
