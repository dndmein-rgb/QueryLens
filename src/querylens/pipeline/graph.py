"""The LangGraph workflow: load schema, generate, validate, execute, format.

Each node reads from and writes to a shared PipelineState. A failure at any
step records error and error_category and routes to format, which always runs
last. There are no loops in Phase 1.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from time import perf_counter
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from querylens.llm import LLM
from querylens.pipeline.feedback import correction_message
from querylens.pipeline.output import Clarification, GenerationError, SqlAnswer, parse_output
from querylens.pipeline.policy import RetryPolicy
from querylens.pipeline.prompt import SYSTEM_PROMPT, build_user_prompt
from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import QueryResult, run_query
from querylens.safety.policy import Policy
from querylens.safety.validator import ValidatedQuery
from querylens.safety.validator import validate as validate_sql


class PipelineState(TypedDict, total=False):
    """Shared state for one question. Keys are optional because nodes add them as they run."""

    question: str
    today: date
    schema_text: str
    session_answers: dict[str, str]
    generated: SqlAnswer
    clarification: Clarification
    validated: ValidatedQuery
    result: QueryResult
    error: str
    error_category: str
    failed_sql: str | None
    tokens: int
    attempts: int
    attempt_log: list[AttemptRecord]
    answer: Answer


@dataclass(frozen=True)
class AttemptRecord:
    """One generation attempt, kept for the eval report.

    Attributes:
        number: 1-based attempt number.
        error_category: Why the attempt failed, or None if it succeeded.
        tokens: Tokens spent on this attempt.
    """

    number: int
    error_category: str | None
    tokens: int


@dataclass(frozen=True)
class Answer:
    """The final output of one question, ready for the CLI, API, or evals.

    Exactly one of ``sql`` or ``clarification`` is set on a successful turn.
    """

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
    attempts: int = 1
    attempt_log: tuple[AttemptRecord, ...] = ()
    clarification: Clarification | None = None


@dataclass(frozen=True)
class PipelineDeps:
    """Collaborators the nodes need."""

    llm: LLM
    load_schema: Callable[[], str]
    dsn: str
    policy: Policy
    retry: RetryPolicy = field(default_factory=RetryPolicy)


PipelineGraph = CompiledStateGraph[PipelineState, None, PipelineState, PipelineState]


def build_graph(deps: PipelineDeps) -> PipelineGraph:
    """Construct and compile the pipeline with a bounded correction loop."""

    def load_schema(state: PipelineState) -> dict[str, Any]:
        try:
            schema_text = deps.load_schema()
        except Exception as exc:
            return {
                "error": f"Failed to load database schema: {exc}",
                "error_category": "database",
            }
        return {"schema_text": schema_text, "attempts": 0, "attempt_log": []}

    def generate(state: PipelineState) -> dict[str, Any]:
        question = state.get("question")
        today = state.get("today")
        schema_text = state.get("schema_text")
        if question is None or today is None or schema_text is None:
            return {"error": "Missing required input", "error_category": "generation"}

        attempt = state.get("attempts", 0) + 1
        correction = None
        error = state.get("error")
        error_category = state.get("error_category")

        if error and error_category and attempt > 1:
            correction = correction_message(
                error_category,
                state.get("failed_sql"),
                error,
            )

        tokens = 0
        try:
            user = build_user_prompt(
                question,
                schema_text,
                today,
                correction,
                state.get("session_answers"),
            )
            response = deps.llm.complete(SYSTEM_PROMPT, user)
            tokens = response.input_tokens + response.output_tokens
            parsed = parse_output(response.text)
        except GenerationError as exc:
            return _failed_attempt(state, attempt, "generation", str(exc), None, tokens)
        except Exception as exc:
            return _failed_attempt(
                state, attempt, "generation", f"LLM generation failed: {exc}", None, tokens
            )

        base = {
            "attempts": attempt,
            "tokens": state.get("tokens", 0) + tokens,
            "error": None,
            "error_category": None,
            "failed_sql": None,
        }
        if isinstance(parsed, Clarification):
            return {**base, "clarification": parsed}
        return {**base, "generated": parsed}

    def validate(state: PipelineState) -> dict[str, Any]:
        generated = state.get("generated")
        if generated is None:
            return {"error": "Generated query is missing", "error_category": "validation"}
        try:
            validated = validate_sql(generated.sql, deps.policy)
        except ValidationError as exc:
            return _failed_attempt(
                state, state.get("attempts", 1), "validation", exc.message, generated.sql, 0
            )
        return {"validated": validated, "error": None, "error_category": None}

    def execute(state: PipelineState) -> dict[str, Any]:
        validated = state.get("validated")
        generated = state.get("generated")
        if validated is None:
            return {"error": "Validated query is missing", "error_category": "database"}
        try:
            result = run_query(deps.dsn, validated, deps.policy)
        except ExecutionError as exc:
            return _failed_attempt(
                state,
                state.get("attempts", 1),
                exc.category,
                exc.message,
                generated.sql if generated else None,
                0,
            )
        return {"result": result, "error": None, "error_category": None}

    def retry(state: PipelineState) -> dict[str, Any]:
        """Pass-through node. Routing decides whether the loop continues."""
        return {}

    def format_answer(state: PipelineState) -> dict[str, Any]:
        question = state.get("question", "")
        generated = state.get("generated")
        result = state.get("result")
        clarification = state.get("clarification")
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
            attempts=state.get("attempts", 1),
            attempt_log=tuple(state.get("attempt_log", [])),
            clarification=clarification,
        )
        return {"answer": final_answer}

    graph: StateGraph[PipelineState, None, PipelineState, PipelineState] = StateGraph(PipelineState)

    graph.add_node("load_schema", load_schema)
    graph.add_node("generate", generate)
    graph.add_node("validate", validate)
    graph.add_node("execute", execute)
    graph.add_node("retry", retry)
    graph.add_node("format", format_answer)

    graph.add_edge(START, "load_schema")
    graph.add_conditional_edges("load_schema", _after_load(), ["generate", "format"])
    graph.add_conditional_edges(
        "generate", _after_generate(deps.retry), ["validate", "retry", "format"]
    )
    graph.add_conditional_edges(
        "validate", _after_step("execute", deps.retry), ["execute", "retry", "format"]
    )
    graph.add_conditional_edges("execute", _after_step("format", deps.retry), ["format", "retry"])
    graph.add_edge("retry", "generate")
    graph.add_edge("format", END)

    return graph.compile()


def _failed_attempt(
    state: PipelineState,
    attempt: int,
    category: str,
    detail: str,
    failed_sql: str | None,
    tokens: int,
) -> dict[str, Any]:
    """Record a failure: the error, the attempt log entry, and the token count."""
    log = list(state.get("attempt_log", []))
    log.append(AttemptRecord(number=attempt, error_category=category, tokens=tokens))
    return {
        "error": detail,
        "error_category": category,
        "failed_sql": failed_sql,
        "attempts": attempt,
        "attempt_log": log,
        "tokens": state.get("tokens", 0) + tokens,
    }


def _after_load() -> Callable[[PipelineState], str]:
    def route(state: PipelineState) -> str:
        return "format" if state.get("error") else "generate"

    return route


def _after_step(next_node: str, policy: RetryPolicy) -> Callable[[PipelineState], str]:
    """Continue on success. On failure, retry if the policy allows, otherwise format."""

    def route(state: PipelineState) -> str:
        if not state.get("error"):
            return next_node
        category = state.get("error_category", "")
        if policy.should_retry(
            category,
            attempts=state.get("attempts", 1),
            tokens=state.get("tokens", 0),
        ):
            return "retry"
        return "format"

    return route


def _after_generate(policy: RetryPolicy) -> Callable[[PipelineState], str]:
    """Route a generation result: clarifications end the turn, SQL goes to validate."""

    def route(state: PipelineState) -> str:
        if state.get("clarification") is not None:
            return "format"
        if state.get("error"):
            category = state.get("error_category", "")
            if policy.should_retry(
                category,
                attempts=state.get("attempts", 1),
                tokens=state.get("tokens", 0),
            ):
                return "retry"
            return "format"
        return "validate"

    return route


def answer(
    graph: PipelineGraph,
    question: str,
    today: date | None = None,
    session_answers: dict[str, str] | None = None,
) -> Answer:
    """Answer one question end to end, including any correction attempts.

    Args:
        graph: The compiled pipeline.
        question: The user's question.
        today: Reference date for relative periods. Defaults to the real date.
        session_answers: Earlier clarification answers for this session. Passed
            to the model. The dict is not mutated.

    Returns:
        The `Answer` for this turn.
    """
    if not question.strip():
        raise ValueError("Question cannot be empty")
    started = perf_counter()
    state = graph.invoke(
        {
            "question": question,
            "today": today or date.today(),
            "session_answers": dict(session_answers or {}),
        }
    )
    elapsed_ms = (perf_counter() - started) * 1000
    return replace(state["answer"], latency_ms=round(elapsed_ms, 1))
