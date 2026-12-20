"""The LangGraph workflow: load schema, generate, validate, execute, format.

A clarification reply routes straight to format, so validate and execute are
never reached and an answer can never contain both a question and results.
Each stage emits a structured log event and a span, both carrying the request id.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from time import perf_counter
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from querylens.llm import LLM
from querylens.observability import (
    NO_REQUEST,
    PROMPT_VERSION,
    current_request_id,
    log_event,
    tracer,
)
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

log = logging.getLogger("querylens.pipeline")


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
    """One generation attempt, kept for the eval report and the UI.

    Attributes:
        number: 1-based attempt number.
        error_category: Why the attempt failed, or None if it succeeded.
        tokens: Tokens spent on this attempt.
        rule: The validation rule that rejected the SQL, if any.
    """

    number: int
    error_category: str | None
    tokens: int
    rule: str | None = None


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


def build_graph(deps: PipelineDeps, checkpointer: Any | None = None) -> PipelineGraph:
    """Construct and compile the pipeline with a bounded correction loop.

    Args:
        deps: Collaborators the nodes need.
        checkpointer: Optional LangGraph saver. When given, a run can resume
            after a restart using the same thread id.
    """

    def load_schema(state: PipelineState) -> dict[str, Any]:
        try:
            schema_text = deps.load_schema()
        except Exception as exc:
            log_event(
                log,
                "schema load failed",
                stage="load_schema",
                level=logging.ERROR,
                outcome="failed",
                error_category="database",
            )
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
                log.warning(
                    "structure load failed; joins will be uncertain", extra={"stage": "load_schema"}
                )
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
        request_id = current_request_id() or NO_REQUEST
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
                span.set_attribute("prompt.version", PROMPT_VERSION)
                response = deps.llm.complete(
                    SYSTEM_PROMPT,
                    user,
                    metadata={
                        "prompt_version": PROMPT_VERSION,
                        "attempt": attempt,
                        "stage": "generate",
                        "request_id": request_id,
                    },
                )
            tokens = response.input_tokens + response.output_tokens
            reply = parse_reply(response.text)
        except GenerationError as exc:
            log_event(
                log,
                "model reply unusable",
                stage="generate",
                level=logging.WARNING,
                attempt=attempt,
                outcome="unparseable",
                tokens=tokens,
            )
            return _failed_attempt(state, attempt, "generation", str(exc), None, tokens)
        except Exception as exc:
            log_event(
                log,
                "model call failed",
                stage="generate",
                level=logging.ERROR,
                attempt=attempt,
                outcome="failed",
                category=type(exc).__name__,
            )
            return _failed_attempt(
                state, attempt, "generation", f"LLM generation failed: {exc}", None, tokens
            )

        spent = state.get("tokens", 0) + tokens
        if isinstance(reply, Clarification):
            log_event(
                log,
                "model asked a clarifying question",
                stage="generate",
                attempt=attempt,
                outcome="clarify",
                tokens=tokens,
            )
            return {
                "clarification": reply,
                "attempts": attempt,
                "tokens": spent,
                "error": None,
                "error_category": None,
                "failed_sql": None,
            }

        log_event(
            log,
            "model produced sql",
            stage="generate",
            attempt=attempt,
            outcome="sql",
            tokens=tokens,
            sql=reply.sql,
        )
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
                span.set_attribute("validation.outcome", "rejected")
                span.set_attribute("validation.rule", exc.rule.value)
                log_event(
                    log,
                    "validation rejected",
                    stage="validate",
                    level=logging.WARNING,
                    outcome="rejected",
                    rule=exc.rule.value,
                    sql=generated.sql,
                )
                return _failed_attempt(
                    state, state.get("attempts", 1), "validation", exc.message, generated.sql, 0
                )
            span.set_attribute("validation.outcome", "accepted")
            span.set_attribute("validation.tables", ",".join(sorted(validated.tables)))
        log_event(
            log,
            "validation accepted",
            stage="validate",
            outcome="accepted",
            tables=sorted(validated.tables),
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
                span.set_attribute("execution.outcome", exc.category)
                log_event(
                    log,
                    "query failed",
                    stage="execute",
                    level=logging.WARNING,
                    outcome="failed",
                    category=exc.category,
                    sql=generated.sql if generated else None,
                )
                return _failed_attempt(
                    state,
                    state.get("attempts", 1),
                    exc.category,
                    exc.message,
                    generated.sql if generated else None,
                    0,
                )
            span.set_attribute("execution.outcome", "ok")
            span.set_attribute("db.rows", len(result.rows))
            span.set_attribute("db.elapsed_ms", result.elapsed_ms)
            span.set_attribute("db.estimated_cost", result.estimated_cost)
        log_event(
            log,
            "query executed",
            stage="execute",
            outcome="ok",
            rows=len(result.rows),
            truncated=result.truncated,
            elapsed_ms=result.elapsed_ms,
            estimated_cost=result.estimated_cost,
        )
        return {"result": result, "error": None, "error_category": None}

    def explain(state: PipelineState) -> dict[str, Any]:
        """Describe the executed query: its tables, assumptions, and join evidence."""
        validated = state.get("validated")
        generated = state.get("generated")
        if validated is None or generated is None:
            return {}
        with tracer().start_as_current_span("pipeline.explain") as span:
            detail = build_explanation(
                tables=validated.tables,
                joins=validated.joins,
                assumptions=generated.assumptions,
                schema=state.get("structure"),
            )
            span.set_attribute("explain.uncertain_joins", len(detail.uncertain_joins))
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
            with tracer().start_as_current_span("pipeline.chart") as span:
                chart, chart_skipped = chart_for(
                    generated.chart,
                    list(result.columns),
                    [list(row) for row in result.rows],
                )
                span.set_attribute("chart.drawn", chart is not None)
                if chart_skipped:
                    span.set_attribute("chart.skipped", chart_skipped)
            if chart_skipped:
                log_event(
                    log,
                    "chart skipped",
                    stage="chart",
                    outcome="skipped",
                    chart_skipped=chart_skipped,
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

    return graph.compile(checkpointer=checkpointer)


def _failed_attempt(
    state: PipelineState,
    attempt: int,
    category: str,
    detail: str,
    failed_sql: str | None,
    tokens: int,
) -> dict[str, Any]:
    """Record a failure: the error, the attempt log entry, and the token count."""
    log_entries = list(state.get("attempt_log", []))
    log_entries.append(AttemptRecord(number=attempt, error_category=category, tokens=tokens))
    return {
        "error": detail,
        "error_category": category,
        "failed_sql": failed_sql,
        "attempts": attempt,
        "attempt_log": log_entries,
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
            log_event(
                log,
                "retrying",
                stage="retry",
                attempt=state.get("attempts", 1),
                error_category=category,
            )
            return "retry"
        return "format"

    return route_after_step


def _outcome(result: Answer) -> str:
    if result.clarification_question is not None:
        return "clarify"
    if result.error is not None:
        return "error"
    return "answered"


def answer(
    graph: PipelineGraph,
    question: str,
    today: date | None = None,
    clarifications: Sequence[str] = (),
    history: Sequence[Turn] = (),
    session_id: str | None = None,
) -> Answer:
    """Answer one question end to end, including any correction attempts.

    Args:
        graph: The compiled pipeline.
        question: The natural-language question.
        today: Reference date. Defaults to the real date.
        clarifications: The user's earlier answers in this session, passed to the model.
        history: Prior turns in this session, oldest first.
        session_id: The conversation session. Combined with a fresh suffix so each
            question runs on its own checkpoint thread. When None, a standalone
            thread id is used.

    Returns:
        An `Answer`. It may be a result, an error, or a clarifying question.
    """
    if not question.strip():
        raise ValueError("Question cannot be empty")

    # One thread per question, so checkpoints never mix across questions.
    # Conversation memory lives in the session store, not in the checkpoints.
    thread_id = f"{session_id or 'standalone'}:{uuid.uuid4().hex}"

    started = perf_counter()
    with tracer().start_as_current_span("pipeline.answer") as span:
        state = graph.invoke(
            {
                "question": question,
                "today": today or date.today(),
                "clarifications": list(clarifications),
                "history": list(history),
            },
            config={"configurable": {"thread_id": thread_id}},
        )
        elapsed_ms = round((perf_counter() - started) * 1000, 1)
        final = replace(state["answer"], latency_ms=elapsed_ms)
        span.set_attribute("answer.outcome", _outcome(final))
        span.set_attribute("answer.attempts", final.attempts)
        span.set_attribute("answer.tokens", final.tokens)
        span.set_attribute("answer.latency_ms", elapsed_ms)
        span.set_attribute("answer.thread_id", thread_id)

    log_event(
        log,
        "question answered",
        stage="answer",
        outcome=_outcome(final),
        attempts=final.attempts,
        tokens=final.tokens,
        latency_ms=elapsed_ms,
        error_category=final.error_category,
    )
    return final
