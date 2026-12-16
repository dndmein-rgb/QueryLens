import pytest
from fastapi.testclient import TestClient

from querylens.api import create_app
from querylens.config import Settings
from querylens.export import TRUNCATION_MARKER, ExportRefused, stream_csv
from querylens.llm import ScriptedLLM
from querylens.safety.policy import Policy


def _client(dsn: str, policy: Policy | None = None) -> TestClient:
    settings = Settings(
        readonly_dsn=dsn,
        databases={"sample": dsn},
        policy=policy or Policy(),
        model="test-model",
    )
    return TestClient(create_app(settings, llm=ScriptedLLM([]), schema_loader=lambda: "x"))


def test_export_returns_csv_with_header(ro_dsn: str) -> None:
    client = _client(ro_dsn)
    response = client.post(
        "/export.csv",
        json={"sql": "SELECT id, name FROM regions ORDER BY id"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().splitlines()
    assert lines[0] == "id,name"
    assert len(lines) == 6  # header plus five regions


def test_export_marks_truncation_as_the_last_line(ro_dsn: str) -> None:
    lines = list(stream_csv(ro_dsn, "SELECT id FROM customers", Policy(row_limit=3)))
    assert lines[-1] == TRUNCATION_MARKER + "\n"
    assert len(lines) == 1 + 3 + 1  # header, three rows, marker


def test_export_without_truncation_has_no_marker(ro_dsn: str) -> None:
    lines = list(stream_csv(ro_dsn, "SELECT id FROM regions", Policy(row_limit=10)))
    assert TRUNCATION_MARKER + "\n" not in lines
    assert len(lines) == 1 + 5  # header, five regions


def test_export_rejects_writes_with_422(ro_dsn: str) -> None:
    response = _client(ro_dsn).post("/export.csv", json={"sql": "DELETE FROM regions"})
    assert response.status_code == 422


def test_export_rejects_system_catalogs(ro_dsn: str) -> None:
    with pytest.raises(ExportRefused):
        list(stream_csv(ro_dsn, "SELECT * FROM pg_authid"))


def test_export_surfaces_database_errors_with_type_name(ro_dsn: str) -> None:
    with pytest.raises(ExportRefused) as info:
        list(stream_csv(ro_dsn, "SELECT * FROM no_such_table_xyz"))
    assert "ExportRefused" not in str(info.value)
