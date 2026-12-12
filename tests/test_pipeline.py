"""Pipeline tests. Failure paths run offline. The success path uses the read-only DSN."""

from datetime import date

from querylens.app import make_graph
from querylens.llm import LLM, ScriptedLLM
from querylens.pipeline.graph import PipelineGraph, answer
from querylens.pipeline.policy import RetryPolicy

STUB_SCHEMA = "regions\n  id int PK\n  name text\n  country text"
UNUSED_DSN = "postgresql://unused"
TODAY = date(2026, 7, 1)


def _graph(llm: LLM, retry: RetryPolicy | None = None) -> PipelineGraph:
    return make_graph(
        dsn=UNUSED_DSN,
        llm=llm,
        schema_loader=lambda: STUB_SCHEMA,
        retry=retry,
    )


def test_malformed_model_output_is_a_generation_error():
    llm = ScriptedLLM(["I cannot answer that."])
    result = answer(_graph(llm, RetryPolicy(max_attempts=1)), "anything", TODAY)
    assert result.error_category == "generation"
    assert len(llm.calls) == 1


def test_dangerous_sql_is_rejected_and_never_executed():
    reply = '{"sql": "DROP TABLE orders", "explanation": "x", "assumptions": []}'
    llm = ScriptedLLM([reply])
    result = answer(_graph(llm, RetryPolicy(max_attempts=1)), "drop everything", TODAY)
    assert result.error_category == "validation"
    assert result.sql == "DROP TABLE orders"
    assert result.rows == ()
    assert len(llm.calls) == 1


def test_successful_question_returns_rows(ro_dsn):
    reply = (
        '{"sql": "SELECT COUNT(*) AS n FROM regions", '
        '"explanation": "Counts regions.", "assumptions": []}'
    )
    graph = make_graph(
        dsn=ro_dsn,
        llm=ScriptedLLM([reply]),
        schema_loader=lambda: STUB_SCHEMA,
    )
    result = answer(graph, "How many regions are there?", TODAY)
    assert result.error is None
    assert result.columns == ("n",)
    assert result.rows == ((5,),)
