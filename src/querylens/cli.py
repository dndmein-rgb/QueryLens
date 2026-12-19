"""Command-line entry point: ``querylens ask`` and ``querylens eval``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from querylens.app import make_cache, make_graph
from querylens.config import Settings, load_settings
from querylens.evals.conversations import (
    CONVERSATIONS,
    load_conversations,
    run_conversation,
    summarize,
)
from querylens.llm import LLMError, build_llm
from querylens.pipeline.graph import Answer, answer

MAX_PRINTED_ROWS = 20


def _audit(last: int) -> int:
    """Print recent audit rows. Needs the auth database and the audit table."""
    from querylens.audit import recent_audit
    from querylens.config import load_settings as _settings
    from querylens.observability import configure_logging

    configure_logging()
    settings = _settings()
    if not settings.auth_dsn:
        print("QUERYLENS_AUTH_DSN is not set", file=sys.stderr)
        return 1

    import psycopg

    @contextmanager
    def connect():
        with psycopg.connect(settings.auth_dsn) as conn:
            yield conn

    for row in recent_audit(connect, limit=last):
        question = (row["question"] or "")[:60]
        print(
            f"{row['created_at']:%Y-%m-%d %H:%M:%S} "
            f"{row['outcome']:<9} rows={row['row_count']} "
            f"tokens={row['tokens']} {row['latency_ms']} ms  {question}"
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and dispatch to a subcommand.

    Args:
        argv: Arguments without the program name. Defaults to ``sys.argv[1:]``.

    Returns:
        A process exit code: 0 on success, 1 on a failed question or a
        configuration error.
    """
    parser = argparse.ArgumentParser(prog="querylens")
    sub = parser.add_subparsers(dest="command", required=True)

    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--db", default="sample", help="database id from settings")

    chat = sub.add_parser("chat", help="ask follow-up questions in a session")
    chat.add_argument("--db", default="sample", help="database id from settings")
    chat.add_argument("--session", default=None, help="resume a session id (needs Redis)")

    evaluate = sub.add_parser("eval", help="run the gold-set evaluation")
    evaluate.add_argument("--gold", type=Path, default=Path("evals/gold/phase1.jsonl"))
    evaluate.add_argument("--gate", action="store_true", help="fail on accuracy regression")
    evaluate.add_argument("--promote", action="store_true", help="make this run the baseline")
    evaluate.add_argument("--margin", type=float, default=0.02, help="allowed accuracy drop")

    audit_cmd = sub.add_parser("audit", help="show recent audited questions")
    audit_cmd.add_argument("--last", type=int, default=20, help="rows to show (1-500)")

    args = parser.parse_args(argv)

    try:
        settings = load_settings()
        if args.command == "ask":
            return _ask(settings, args.question, args.db)
        if args.command == "chat":
            return _chat(settings, args.db, args.session)
        if args.command == "audit":
            return _audit(args.last)
        return _eval(settings, args.gold, args.gate, args.promote, args.margin)
    except (LLMError, ValueError) as exc:
        # Configuration problems get a one-line message, not a traceback.
        print(f"configuration error: {exc}", file=sys.stderr)
        return 1


def _ask(settings: Settings, question: str, db: str) -> int:
    """Answer a question against one database and print the result.

    Args:
        settings: Runtime settings.
        question: The natural-language question.
        db: A database id from ``settings.databases``.

    Returns:
        0 if the question succeeded, 1 otherwise.
    """
    if db not in settings.databases:
        known = ", ".join(settings.databases)
        print(f"unknown database {db!r}; known: {known}", file=sys.stderr)
        return 1

    cache = make_cache(settings.redis_url, db)
    graph = make_graph(
        dsn=settings.databases[db],
        llm=build_llm(settings.provider, settings.model),
        policy=settings.policy,
        sample_allowlist=settings.sample_allowlist,
        cache=cache,
    )
    result = answer(graph, question)
    print_answer(result)
    return 0 if result.error is None else 1


def _chat(settings: Settings, db: str, session_id: str | None) -> int:
    """Start an interactive conversation. Imported lazily to keep ``ask`` light.

    Args:
        settings: Runtime settings.
        db: A database id from ``settings.databases``.
        session_id: A session to resume, or None.

    Returns:
        0 when the user exits, 1 for an unknown database.
    """
    from querylens.chat import run_chat

    if db not in settings.databases:
        print(f"unknown database {db!r}", file=sys.stderr)
        return 1
    return run_chat(settings, db, session_id)


def _run_conversations(settings: Settings) -> dict[str, Any]:
    """Run the multi-turn gold file. Imported lazily, like the single-question eval."""

    llm = build_llm(settings.provider, settings.model)
    cases = load_conversations(CONVERSATIONS)
    return summarize([run_conversation(settings, llm, c) for c in cases])


def _eval(
    settings: Settings,
    gold: Path,
    gate: bool,
    promote: bool,
    margin: float,
) -> int:
    """Run the evaluation, print the headline metrics, then gate or promote."""
    import shutil

    from querylens.evals.gate import (
        DEFAULT_MARGIN,
        GateError,
        baseline_path,
        run_gate,
    )
    from querylens.evals.gold import load_gold
    from querylens.evals.runner import RUNS_DIR, run_eval

    cases = load_gold(gold)
    llm = build_llm(settings.provider, settings.model)
    report = run_eval(settings, llm, cases)
    print(f"model:               {settings.provider}/{settings.model}")
    print(f"cases:               {report['total']}")
    print(f"execution accuracy:  {report['execution_accuracy']:.1%}")
    print(f"validation rejects:  {report['validation_rejection_rate']:.1%}")
    print(f"errors by category:  {report['errors_by_category']}")
    print(f"median latency:      {report['median_latency_ms']} ms")
    print(f"tokens per question: {report['tokens_per_question']}")
    print(f"recovery by category: {report['recovery_by_category']}")
    print(f"ambiguity:           {report['ambiguity']}")
    conversations = _run_conversations(settings)
    print(
        f"conversations:{conversations['conversations_passed']}/"
        f"{conversations['conversations']} passed"
    )
    print(f"consistency rate:    {conversations['consistency_rate']}")

    saved = max(RUNS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)

    if promote:
        shutil.copyfile(saved, baseline_path(RUNS_DIR))
        print(f"promoted {saved.name} to baseline")
        return 0

    if gate:
        try:
            result = run_gate(RUNS_DIR, saved, margin or DEFAULT_MARGIN)
        except GateError as exc:
            print(f"gate error: {exc}", file=sys.stderr)
            return 1
        print(result.message())
        return 0 if result.passed else 1

    return 0


def print_answer(result: Answer) -> None:
    """Print an `Answer` in a form a developer can read at a terminal.

    Args:
        result: The answer to display.
    """

    if result.sql:
        print(f"SQL:\n  {result.sql}\n")
    if result.explanation:
        print(f"Explanation: {result.explanation}")
    for item in result.assumptions:
        print(f"Assumption:  {item}")
    if result.tables:
        print(f"Tables:      {', '.join(result.tables)}")
    for join in result.joins:
        status = "UNCERTAIN" if join.confidence == "uncertain" else "declared"
        print(f"Join [{status}]: {join.left} = {join.right} ({join.reason})")
    if result.clarification_question:
        print(f"Clarification needed: {result.clarification_question}")
        for number, option in enumerate(result.clarification_options, start=1):
            print(f"  {number}. {option}")
        return
    if result.error:
        print(f"\nError [{result.error_category}]: {result.error}")
        return
    print(f"\n{' | '.join(result.columns)}")
    for row in result.rows[:MAX_PRINTED_ROWS]:
        print(" | ".join(str(v) for v in row))
    if result.truncated:
        print("(result truncated at the row limit)")
    print(f"\n{len(result.rows)} row(s) in {result.latency_ms} ms")


if __name__ == "__main__":
    raise SystemExit(main())
