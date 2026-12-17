"""Routing tests. Offline: the analysis runner is replaced, so no database is needed."""

from fastapi.testclient import TestClient

from querylens import api as api_module
from querylens.analysis.service import AnalysisReport
from querylens.api import create_app
from querylens.config import Settings
from querylens.llm import ScriptedLLM

UNUSED = "postgresql://unused"


def _client() -> TestClient:
    settings = Settings(readonly_dsn=UNUSED, databases={"sample": UNUSED}, model="test")
    app = create_app(settings, llm=ScriptedLLM([]), schema_loader=lambda: "regions")
    return TestClient(app)


def test_comparison_question_is_answered_by_analysis(monkeypatch) -> None:
    def fake_run(intent, dsn, cfg, llm, today, schema=None):
        return AnalysisReport(
            kind="compare",
            summary="Summary text.",
            summary_source="model",
            columns=("segment", "change"),
            rows=(("North", -4000),),
            sql="SELECT 1",
            tables=("orders",),
            joins=(),
            assumptions=("An assumption.",),
            totals={"current_total": 1000},
        )

    monkeypatch.setattr(api_module, "run_analysis", fake_run)
    body = _client().post("/query", json={"question": "Why did revenue drop last month?"}).json()

    assert body["analysis"]["kind"] == "compare"
    assert body["analysis"]["grounded"] is True
    assert body["explanation"] == "Summary text."
    assert body["rows"] == [["North", -4000]]
    assert body["error"] is None


def test_plain_question_does_not_reach_analysis(monkeypatch) -> None:
    def fail_run(*args, **kwargs):
        raise AssertionError("analysis must not run for ordinary questions")

    monkeypatch.setattr(api_module, "run_analysis", fail_run)
    reply = '{"sql": "DELETE FROM regions", "explanation": "x", "assumptions": []}'
    settings = Settings(readonly_dsn=UNUSED, databases={"sample": UNUSED}, model="test")
    app = create_app(settings, llm=ScriptedLLM([reply]), schema_loader=lambda: "regions")
    body = TestClient(app).post("/query", json={"question": "delete regions"}).json()

    assert body["error_category"] == "validation"
    assert body["analysis"] is None


def test_analysis_failure_is_returned_as_an_error_not_a_500(monkeypatch) -> None:
    from querylens.safety.errors import ExecutionError

    def boom(*args, **kwargs):
        raise ExecutionError("timeout", "statement timed out")

    monkeypatch.setattr(api_module, "run_analysis", boom)
    response = _client().post("/query", json={"question": "Why did revenue drop?"})

    assert response.status_code == 200
    assert response.json()["error_category"] == "timeout"
