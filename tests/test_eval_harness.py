"""The eval harness must score correct SQL as correct and wrong SQL as wrong.

If this fails, the harness itself is broken, and every eval number after it
is suspect.
"""

import json
from collections.abc import Mapping
from pathlib import Path

from querylens.config import Settings
from querylens.evals.gold import GoldCase, load_gold
from querylens.evals.runner import run_eval
from querylens.llm import LLM, LLMResponse

GOLD = Path("evals/gold/phase1.jsonl")


def _question_from(user_prompt: str) -> str:
    """Extract the question line that build_user_prompt writes."""
    for line in user_prompt.splitlines():
        if line.startswith("Question: "):
            return line.removeprefix("Question: ")
    raise AssertionError("no 'Question: ' line in prompt")


class ReferenceLLM:
    """Answers every gold question with its reference SQL, or asks for clarify cases.

    Args:
        cases: Gold cases, used to look up each question's expectation and reference.
        overrides: Maps a question to SQL to return instead of the reference.
    """

    def __init__(
        self,
        cases: list[GoldCase],
        overrides: dict[str, str] | None = None,
    ) -> None:
        self._cases = {case.question: case for case in cases}
        self._overrides = overrides or {}

    def complete(
        self,
        system: str,
        user: str,
        metadata: Mapping[str, str | int] | None = None,
    ) -> LLMResponse:
        question = _question_from(user)
        case = self._cases[question]
        if question in self._overrides:
            payload: dict[str, object] = {
                "kind": "sql",
                "sql": self._overrides[question],
                "explanation": "test",
                "assumptions": [],
            }
        elif case.expects == "clarify":
            payload = {
                "kind": "clarify",
                "question": "Which one do you mean?",
                "options": ["first", "second"],
            }
        else:
            payload = {
                "kind": "sql",
                "sql": case.reference_sql,
                "explanation": "test",
                "assumptions": [],
            }
        return LLMResponse(text=json.dumps(payload), input_tokens=0, output_tokens=0)


def _settings(ro_dsn: str) -> Settings:
    return Settings(readonly_dsn=ro_dsn, databases={"sample": ro_dsn})


def test_reference_answers_score_fully_correct(ro_dsn: str, tmp_path: Path) -> None:
    cases = load_gold(GOLD)
    llm: LLM = ReferenceLLM(cases)

    report = run_eval(_settings(ro_dsn), llm, cases, runs_dir=tmp_path)

    failures = [c for c in report["cases"] if c["status"] != "correct"]
    assert failures == [], failures
    assert report["execution_accuracy"] == 1.0


def test_wrong_answer_is_scored_wrong(ro_dsn: str, tmp_path: Path) -> None:
    cases = load_gold(GOLD)
    target = next(c for c in cases if c.id == "count-customers")
    llm: LLM = ReferenceLLM(cases, overrides={target.question: "SELECT 0 AS n"})

    report = run_eval(_settings(ro_dsn), llm, cases, runs_dir=tmp_path)

    status = {c["case_id"]: c["status"] for c in report["cases"]}
    assert status["count-customers"] == "wrong_result"
    assert report["execution_accuracy"] < 1.0


def test_report_is_written_to_disk(ro_dsn: str, tmp_path: Path) -> None:
    cases = load_gold(GOLD)
    run_eval(_settings(ro_dsn), ReferenceLLM(cases), cases, runs_dir=tmp_path)
    written = list(tmp_path.glob("*.json"))
    assert len(written) == 1
