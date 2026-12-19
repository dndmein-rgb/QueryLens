"""CLI tests: argument handling, exit codes, and output for ask."""

from collections.abc import Iterable

import pytest

from querylens import cli
from querylens.app import make_graph as real_make_graph
from querylens.config import Settings
from querylens.llm import LLM, ScriptedLLM
from querylens.pipeline.graph import PipelineGraph
from querylens.safety.policy import Policy
from tests.helpers import TEST_SECRET

STUB_SCHEMA = "regions\n  id int PK\n  name text"


def _settings(dsn: str) -> Settings:
    return Settings(
        readonly_dsn=dsn, databases={"sample": dsn}, model="test-model", jwt_secret=TEST_SECRET
    )


def _graph_with_stub_schema(
    *,
    dsn: str,
    llm: LLM,
    policy: Policy,
    sample_allowlist: Iterable[tuple[str, str]],
    cache: object | None = None,
) -> PipelineGraph:
    """Stand in for make_graph so tests do not need schema introspection."""
    return real_make_graph(
        dsn=dsn,
        llm=llm,
        policy=policy,
        sample_allowlist=sample_allowlist,
        schema_loader=lambda: STUB_SCHEMA,
    )


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, ro_dsn: str) -> pytest.MonkeyPatch:
    monkeypatch.setattr(cli, "load_settings", lambda: _settings(ro_dsn))
    monkeypatch.setattr(cli, "make_graph", _graph_with_stub_schema)
    return monkeypatch


def test_ask_prints_rows_and_exits_zero(
    wired: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reply = (
        '{"sql": "SELECT COUNT(*) AS n FROM regions", '
        '"explanation": "Counts regions.", "assumptions": []}'
    )
    wired.setattr(cli, "build_llm", lambda provider, model: ScriptedLLM([reply]))

    code = cli.main(["ask", "How many regions are there?"])

    out = capsys.readouterr().out
    assert code == 0
    assert "\n5\n" in out
    assert "1 row(s)" in out


def test_ask_rejected_query_exits_one_with_category(
    wired: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reply = '{"sql": "DELETE FROM orders", "explanation": "x", "assumptions": []}'
    wired.setattr(cli, "build_llm", lambda provider, model: ScriptedLLM([reply]))

    code = cli.main(["ask", "delete everything"])

    out = capsys.readouterr().out
    assert code == 1
    assert "Error [validation]" in out


def test_ask_unknown_database_exits_one(
    wired: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main(["ask", "anything", "--db", "nope"])

    assert code == 1
    assert "unknown database 'nope'" in capsys.readouterr().err


def test_missing_api_key_is_a_configuration_error(
    wired: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wired.delenv("GROQ_API_KEY", raising=False)

    code = cli.main(["ask", "anything"])

    err = capsys.readouterr().err
    assert code == 1
    assert "configuration error" in err
    assert "GROQ_API_KEY" in err
