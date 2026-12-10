"""The LangGraph workflow: load schema, generate, validate, execute, format.

Each node reads from and writes to a shared PipelineState. A failure at any
step records error and error_category and routes to format, which always runs
last. There are no loops in Phase 1.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from time import perf_counter
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from querylens.llm import LLM
from querylens.pipeline.output import GeneratedQuery, GenerationError, parse_generated
from querylens.pipeline.prompt import SYSTEM_PROMPT, build_user_prompt
from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import QueryResult, run_query
from querylens.safety.policy import Policy
from querylens.safety.validator import ValidatedQuery
from querylens.safety.validator import validate as validate_sql


class PipelineState(TypedDict, total=False):
    """The shared state that flows through the graph.

    Keys are optional because each node adds its own. A node that fails
    leaves later keys unset, which format reads with .get().
    """

    question: str
    today: date
    schema_text: str
    generated: GeneratedQuery
    validated: ValidatedQuery
    result: QueryResult
    error: str
    error_category: str
    tokens: int
    answer: Answer


@dataclass(frozen=True)
class Answer:
    """The final output of one question, ready for the CLI, API, or evals."""

    question: str
    sql: str | None
    explanation: str
    assumptions: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool
    error: str | None
    error_category: str | None
    tokens: int
    latency_ms: float


@dataclass(frozen=True)
class PipelineDeps:
    """Collaborators the nodes need."""

    llm: LLM
    load_schema: Callable[[], str]
    dsn: str
    policy: Policy


#: The compiled pipeline type, with all four LangGraph generics spelled out.
#: Using one alias everywhere avoids partially unknown types.
PipelineGraph = CompiledStateGraph[PipelineState, None, PipelineState, PipelineState]


def build_graph(deps: PipelineDeps) -> PipelineGraph:
    """Construct and compile the Phase 1 pipeline."""

    def load_schema(state: PipelineState) -> dict[str, Any]:
        """Fetch the schema text the prompt needs."""
        try:
            schema_text = deps.load_schema()
        except Exception as exc:
            return {
                "error": f"Failed to load database schema: {exc}",
                "error_category": "database",
            }

        return {"schema_text": schema_text}

    def generate(state: PipelineState) -> dict[str, Any]:
        """Ask the model for SQL and parse the structured reply."""
        question = state.get("question")
        today = state.get("today")
        schema_text = state.get("schema_text")

        if question is None or today is None or schema_text is None:
            return {
                "error": "Missing required input for SQL generation",
                "error_category": "generation",
            }

        tokens = 0

        try:
            user = build_user_prompt(question, schema_text, today)
            response = deps.llm.complete(SYSTEM_PROMPT, user)
            tokens = response.input_tokens + response.output_tokens
            generated = parse_generated(response.text)

        except GenerationError as exc:
            return {
                "error": str(exc),
                "error_category": "generation",
                "tokens": tokens,
            }

        except Exception as exc:
            return {
                "error": f"LLM generation failed: {exc}",
                "error_category": "generation",
                "tokens": tokens,
            }

        return {"generated": generated, "tokens": tokens}

    def validate(state: PipelineState) -> dict[str, Any]:
        """Check the generated SQL against the safety policy."""
        generated = state.get("generated")

        if generated is None:
            return {
                "error": "Generated query is missing",
                "error_category": "validation",
            }

        try:
            validated = validate_sql(generated.sql, deps.policy)
        except ValidationError as exc:
            return {"error": exc.message, "error_category": "validation"}

        return {"validated": validated}

    def execute(state: PipelineState) -> dict[str, Any]:
        """Run the validated query through the executor."""
        validated = state.get("validated")

        if validated is None:
            return {
                "error": "Validated query is missing",
                "error_category": "database",
            }

        try:
            result = run_query(deps.dsn, validated, deps.policy)
        except ExecutionError as exc:
            return {"error": exc.message, "error_category": exc.category}

        return {"result": result}

    def format_answer(state: PipelineState) -> dict[str, Any]:
        """Collapse the state into an Answer. Latency is filled in by answer()."""
        question = state.get("question", "")
        generated = state.get("generated")
        result = state.get("result")

        final_answer = Answer(
            question=question,
            sql=generated.sql if generated else None,
            explanation=generated.explanation if generated else "",
            assumptions=tuple(generated.assumptions) if generated else (),
            columns=result.columns if result else (),
            rows=result.rows if result else (),
            truncated=result.truncated if result else False,
            error=state.get("error"),
            error_category=state.get("error_category"),
            tokens=state.get("tokens", 0),
            latency_ms=0.0,
        )

        return {"answer": final_answer}

    graph: StateGraph[PipelineState, None, PipelineState, PipelineState] = StateGraph(PipelineState)

    graph.add_node("load_schema", load_schema)
    graph.add_node("generate", generate)
    graph.add_node("validate", validate)
    graph.add_node("execute", execute)
    graph.add_node("format", format_answer)

    graph.add_edge(START, "load_schema")
    graph.add_conditional_edges(
        "load_schema",
        _route_on_error("generate"),
        ["generate", "format"],
    )
    graph.add_conditional_edges(
        "generate",
        _route_on_error("validate"),
        ["validate", "format"],
    )
    graph.add_conditional_edges(
        "validate",
        _route_on_error("execute"),
        ["execute", "format"],
    )
    graph.add_conditional_edges(
        "execute",
        _route_on_error("format"),
        ["format"],
    )
    graph.add_edge("format", END)

    return graph.compile()


def _route_on_error(next_node: str) -> Callable[[PipelineState], str]:
    """Route to format when an error has been recorded."""

    def route(state: PipelineState) -> str:
        return "format" if state.get("error") else next_node

    return route


def answer(
    graph: PipelineGraph,
    question: str,
    today: date | None = None,
) -> Answer:
    """Answer one question end to end.

    Args:
        graph: A graph from build_graph.
        question: The user's question.
        today: Reference date. Defaults to the current date.

    Returns:
        An Answer, whether the question succeeded or failed.
    """
    if not question.strip():
        raise ValueError("Question cannot be empty")

    started = perf_counter()

    state = graph.invoke(
        {
            "question": question,
            "today": today or date.today(),
        }
    )

    elapsed_ms = (perf_counter() - started) * 1000

    return replace(
        state["answer"],
        latency_ms=round(elapsed_ms, 1),
    )
