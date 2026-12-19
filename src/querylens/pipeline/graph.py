"""The LangGraph workflow: load schema, generate, validate, execute, format.

Phase 2 M6 adds a terminal branch. Generation may return a clarifying question
instead of SQL. That branch routes straight to format, so validate and execute
are never reached and an answer can never contain both a question and results.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from time import perf_counter
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from querylens.llm import LLM
from querylens.observability import PROMPT_VERSION, tracer
from querylens.pipeline.chart_step import chart_for
from querylens.pipeline.explain import Explanation, JoinCheck, build_explanation
from querylens.pipeline.feedback import correction_message
from querylens.pipeline.output import Clarification, GeneratedQuery, GenerationError, parse_reply
from querylens.pipeline.policy import RetryPolicy
from querylens.pipeline.prompt import SYSTEM_PROMPT, build_user_prompt
from querylens.pipeline.session import Turn
from querylens.safety.errors import ExecutionError, ValidationError
from querylens.safety.executor import QueryResult, run_query
from querylens.safety.policy import Policy
from querylens.safety.validator import ValidatedQuery
from querylens.safety.validator import validate as validate_sql
from querylens.schema.models import Schema


class PipelineState(TypedDict, total=False):
    """Shared state for one question. Keys are optional because nodes add them as they run."""

    question: str
    today: date
    clarifications: list[str]
    history: list[Turn]
    schema_text: str
    generated: GeneratedQuery
    clarification: Clarification
    structure: Schema | None
    validated: ValidatedQuery
    result: QueryResult
    detail: Explanation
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

    A clarifying answer has ``clarification_question`` set, no SQL, no rows,
    and no error. A successful answer may carry a validated ``chart`` payload,
    or a ``chart_skipped`` reason when the model proposed a chart that did not
    validate. The chart fields are never set on a clarifying answer.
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
    clarification_question: str | None = None
    clarification_options: tuple[str, ...] = ()
    tables: tuple[str, ...] = ()
    joins: tuple[JoinCheck, ...] = ()
    chart: dict[str, Any] | None = None
    chart_skipped: str | None = None

    @property
    def uncertain_joins(self) -> tuple[JoinCheck, ...]:
        """Joins the schema does not prove. Empty when every join is declared."""
        return tuple(j for j in self.joins if j.confidence == "uncertain")


@dataclass(frozen=True)
class PipelineDeps:
    """Collaborators the nodes need."""

    llm: LLM
    load_schema: Callable[[], str]
    dsn: str
    policy: Policy
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    load_structure: Callable[[], Schema] | None = None
    registry: Any | None = None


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
        structure: Schema | None = None
        if deps.load_structure is not None:
            try:
                structure = deps.load_structure()
            except Exception:
                # A structure failure must not fail the question. Joins will be uncertain.
                structure = None
        return {
            "schema_text": schema_text,
            "structure": structure,
            "attempts": 0,
            "attempt_log": [],
        }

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
                state.get("clarifications", []),
                state.get("history", []),
            )
            with tracer().start_as_current_span("pipeline.generate") as span:
                span.set_attribute("attempt", attempt)
                response = deps.llm.complete(
                    SYSTEM_PROMPT,
                    user,
                    metadata={
                        "prompt_version": PROMPT_VERSION,
                        "attempt": attempt,
                        "stage": "generate",
                    },
                )
            tokens = response.input_tokens + response.output_tokens
            reply = parse_reply(response.text)
        except GenerationError as exc:
            return _failed_attempt(state, attempt, "generation", str(exc), None, tokens)
        except Exception as exc:
            return _failed_attempt(
                state, attempt, "generation", f"LLM generation failed: {exc}", None, tokens
            )

        spent = state.get("tokens", 0) + tokens
        if isinstance(reply, Clarification):
            return {
                "clarification": reply,
                "attempts": attempt,
                "tokens": spent,
                "error": None,
                "error_category": None,
                "failed_sql": None,
            }
        return {
            "generated": reply,
            "attempts": attempt,
            "tokens": spent,
            "error": None,
            "error_category": None,
            "failed_sql": None,
        }

    def validate(state: PipelineState) -> dict[str, Any]:
        generated = state.get("generated")
        if generated is None:
            return {"error": "Generated query is missing", "error_category": "validation"}
        with tracer().start_as_current_span("pipeline.validate") as span:
            try:
                validated = validate_sql(generated.sql, deps.policy)
            except ValidationError as exc:
                span.set_attribute("validation.rule", exc.rule.value)
                return _failed_attempt(
                    state, state.get("attempts", 1), "validation", exc.message, generated.sql, 0
                )
        return {"validated": validated, "error": None, "error_category": None}

    def execute(state: PipelineState) -> dict[str, Any]:
        validated = state.get("validated")
        generated = state.get("generated")
        if validated is None:
            return {"error": "Validated query is missing", "error_category": "database"}
        with tracer().start_as_current_span("pipeline.execute") as span:
            try:
                result = run_query(deps.dsn, validated, deps.policy, registry=deps.registry)
            except ExecutionError as exc:
                span.set_attribute("error.category", exc.category)
                return _failed_attempt(
                    state,
                    state.get("attempts", 1),
                    exc.category,
                    exc.message,
                    generated.sql if generated else None,
                    0,
                )
        return {"result": result, "error": None, "error_category": None}

    def explain(state: PipelineState) -> dict[str, Any]:
        """Describe the executed query: its tables, assumptions, and join evidence."""
        validated = state.get("validated")
        generated = state.get("generated")
        if validated is None or generated is None:
            return {}
        detail = build_explanation(
            tables=validated.tables,
            joins=validated.joins,
            assumptions=generated.assumptions,
            schema=state.get("structure"),
        )
        return {"detail": detail}

    def retry(state: PipelineState) -> dict[str, Any]:
        """Pass-through node. Routing decides whether the loop continues."""
        return {}

    def format_answer(state: PipelineState) -> dict[str, Any]:
        question = state.get("question", "")
        attempts = state.get("attempts", 1)
        attempt_log = tuple(state.get("attempt_log", []))
        tokens = state.get("tokens", 0)

        clarification = state.get("clarification")
        if clarification is not None:
            return {
                "answer": Answer(
                    question=question,
                    sql=None,
                    explanation="",
                    assumptions=(),
                    columns=(),
                    rows=(),
                    truncated=False,
                    error=None,
                    error_category=None,
                    tokens=tokens,
                    latency_ms=0.0,
                    attempts=attempts,
                    attempt_log=attempt_log,
                    clarification_question=clarification.question,
                    clarification_options=tuple(clarification.options),
                )
            }

        generated = state.get("generated")
        result = state.get("result")
        detail = state.get("detail")

        chart: dict[str, Any] | None = None
        chart_skipped: str | None = None
        if generated is not None and result is not None and state.get("error") is None:
            chart, chart_skipped = chart_for(
                generated.chart,
                list(result.columns),
                [list(row) for row in result.rows],
            )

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
            tokens=tokens,
            latency_ms=0.0,
            attempts=attempts,
            attempt_log=attempt_log,
            tables=detail.tables if detail else (),
            joins=detail.joins if detail else (),
            chart=chart,
            chart_skipped=chart_skipped,
        )
        return {"answer": final_answer}

    graph: StateGraph[PipelineState, None, PipelineState, PipelineState] = StateGraph(PipelineState)

    graph.add_node("load_schema", load_schema)
    graph.add_node("generate", generate)
    graph.add_node("validate", validate)
    graph.add_node("execute", execute)
    graph.add_node("explain", explain)
    graph.add_node("retry", retry)
    graph.add_node("format", format_answer)

    graph.add_edge(START, "load_schema")

    graph.add_conditional_edges(
        "load_schema",
        _after_load(),
        ["generate", "format"],
    )

    graph.add_conditional_edges(
        "generate",
        _after_generate(deps.retry),
        ["validate", "retry", "format"],
    )

    graph.add_conditional_edges(
        "validate",
        _after_step("execute", deps.retry),
        ["execute", "retry", "format"],
    )

    graph.add_conditional_edges(
        "execute",
        _after_step("explain", deps.retry),
        ["explain", "retry", "format"],
    )

    graph.add_edge("explain", "format")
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
    def route_after_load(state: PipelineState) -> str:
        return "format" if state.get("error") else "generate"

    return route_after_load


def _after_generate(policy: RetryPolicy) -> Callable[[PipelineState], str]:
    """A clarification ends the run. Otherwise, follow the normal failure routing."""
    proceed = _after_step("validate", policy)

    def route_after_generate(state: PipelineState) -> str:
        if state.get("clarification") is not None:
            return "format"
        return proceed(state)

    return route_after_generate


def _after_step(next_node: str, policy: RetryPolicy) -> Callable[[PipelineState], str]:
    """Continue on success. On failure, retry if the policy allows, otherwise format."""

    def route_after_step(state: PipelineState) -> str:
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

    return route_after_step


def answer(
    graph: PipelineGraph,
    question: str,
    today: date | None = None,
    clarifications: Sequence[str] = (),
    history: Sequence[Turn] = (),
) -> Answer:
    """Answer one question end to end, including any correction attempts.

    Args:
        graph: The compiled pipeline.
        question: The natural-language question.
        today: Reference date. Defaults to the real date.
        clarifications: The user's earlier answers in this session, passed to the model.
        history: Prior turns in this session, oldest first.

    Returns:
        An `Answer`. It may be a result, an error, or a clarifying question.
    """
    if not question.strip():
        raise ValueError("Question cannot be empty")
    started = perf_counter()
    state = graph.invoke(
        {
            "question": question,
            "today": today or date.today(),
            "clarifications": list(clarifications),
            "history": list(history),
        }
    )
    elapsed_ms = (perf_counter() - started) * 1000
    return replace(state["answer"], latency_ms=round(elapsed_ms, 1))
