"""Analysis routing on POST /query."""

import fakeredis
from fastapi.testclient import TestClient

import querylens.api as api_module
from querylens.analysis.service import AnalysisReport
from querylens.api import create_app
from querylens.config import Settings
from querylens.llm import ScriptedLLM
from querylens.safety.errors import ExecutionError
from tests.helpers import TEST_SECRET, _no_db, auth_headers

UNUSED = "postgresql://unused"


def _app(llm: ScriptedLLM):
    settings = Settings(
        readonly_dsn=UNUSED,
        databases={"sample": UNUSED},
        model="test",
        jwt_secret=TEST_SECRET,
        auth_dsn=UNUSED,
    )
    return create_app(
        settings,
        llm=llm,
        schema_loader=lambda: "regions",
        auth_connect=_no_db,
        redis_client=fakeredis.FakeRedis(decode_responses=True),
    )


def _client() -> TestClient:
    return TestClient(_app(ScriptedLLM([])))


def test_comparison_question_is_answered_by_analysis(monkeypatch) -> None:
    def fake_run(intent, dsn, cfg, llm, today, schema=None, registry=None):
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
    body = (
        _client()
        .post(
            "/query",
            json={"question": "Why did revenue drop last month?"},
            headers=auth_headers(),
        )
        .json()
    )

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
    body = (
        TestClient(_app(ScriptedLLM([reply])))
        .post(
            "/query",
            json={"question": "delete regions"},
            headers=auth_headers(),
        )
        .json()
    )

    assert body["error_category"] == "validation"
    assert body["analysis"] is None


def test_analysis_failure_is_returned_as_an_error_not_a_500(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise ExecutionError("timeout", "statement timed out")

    monkeypatch.setattr(api_module, "run_analysis", boom)
    response = _client().post(
        "/query",
        json={"question": "Why did revenue drop?"},
        headers=auth_headers(),
    )

    assert response.status_code == 200
    assert response.json()["error_category"] == "timeout"
