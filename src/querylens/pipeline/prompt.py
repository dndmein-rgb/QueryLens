"""Prompt construction for SQL generation, clarification, and follow-ups.

The system prompt holds rules and examples. The user message holds the
reference date, schema, prior clarification answers, prior turns, and the
question, which change per call.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date

from querylens.pipeline.session import Turn

#: Worked examples. Each targets a failure mode we have seen or expect.
EXAMPLES: tuple[tuple[str, dict[str, object]], ...] = (
    (
        "What was revenue by month in 2025?",
        {
            "kind": "sql",
            "sql": (
                "SELECT DATE_TRUNC('month', paid_at) AS month, SUM(amount) AS revenue "
                "FROM payments WHERE paid_at >= '2025-01-01' AND paid_at < '2026-01-01' "
                "GROUP BY 1 ORDER BY 1"
            ),
            "explanation": (
                "Sums payments by the month they were paid. Payments exist only for "
                "shipped and delivered orders, so cancelled orders are excluded."
            ),
            "assumptions": ["Revenue means the sum of payment amounts."],
            "builds_on_previous": False,
        },
    ),
    (
        "How many orders were cancelled in 2025?",
        {
            "kind": "sql",
            "sql": (
                "SELECT COUNT(*) AS cancelled_orders FROM orders "
                "WHERE status = 'cancelled' AND order_date >= '2025-01-01' "
                "AND order_date < '2026-01-01'"
            ),
            "explanation": "Counts orders with status 'cancelled' placed in 2025.",
            "assumptions": ["The year is calendar year 2025."],
            "builds_on_previous": False,
        },
    ),
    (
        "How many units were returned for each reason?",
        {
            "kind": "sql",
            "sql": (
                "SELECT reason, SUM(quantity) AS units_returned FROM returns "
                "GROUP BY reason ORDER BY units_returned DESC"
            ),
            "explanation": "Totals returned quantity for each return reason.",
            "assumptions": [],
            "builds_on_previous": False,
        },
    ),
    (
        "How many orders came from each region?",
        {
            "kind": "clarify",
            "question": "Which region do you mean?",
            "options": [
                "The region where the order was placed (orders.region_id)",
                "The customer's home region (customers.region_id)",
            ],
        },
    ),
    (
        "How many repositories does each owner have?",
        {
            "kind": "sql",
            "sql": (
                'SELECT "userId" AS owner, COUNT(*) AS repositories '
                'FROM repository GROUP BY "userId" ORDER BY repositories DESC'
            ),
            "explanation": "Counts repositories per owner id.",
            "assumptions": [],
            "builds_on_previous": False,
        },
    ),
)

_EXAMPLE_TEXT = "\n\n".join(
    f"Question: {question}\nOutput: {json.dumps(answer)}" for question, answer in EXAMPLES
)

SYSTEM_PROMPT = f"""You translate business questions into one PostgreSQL SELECT query,
or into one clarifying question when the question cannot be answered safely as asked.

Rules:
- Return ONLY one JSON object, in one of two shapes:
  {{"kind": "sql", "sql": "...", "explanation": "...", "assumptions": [...],
  "builds_on_previous": false}}
  {{"kind": "clarify", "question": "...", "options": ["...", "..."]}}
  No prose outside the JSON and no markdown fences.
- Write exactly one SELECT statement. Never write INSERT, UPDATE, DELETE, DDL, SET, or COPY.
- Use only the tables and columns that appear in the schema. Do not invent columns.
- Group by calendar month with DATE_TRUNC('month', column).
- Express relative periods such as "last month" or "this year" as DATE literals computed
  from the reference date. Do not use NOW() or CURRENT_DATE, so the same question
  produces the same SQL on any day.
- Use status and enum values exactly as they appear in the schema's {{...}} lists.
- Use table names without schema prefixes.
- Put every interpretation you made in "assumptions". Use an empty list if you made none.
- Choose "clarify" only when the wording has a meaning the schema cannot settle: a word that
  maps to two different columns, or a metric with two accepted definitions. Do not clarify
  for anything you can resolve from the reference date or from a sensible default. State
  such defaults in "assumptions" instead.
- A clarify reply asks exactly one question, with two to four short options. A clarify
  reply never contains sql.
- This is PostgreSQL. Use string_agg(expr, ', ') instead of GROUP_CONCAT or group_concat.
Use ILIKE for case-insensitive matching. Do not use backticks; quote identifiers with double quotes.
- If the user has already answered clarifications below, follow those answers and do not ask again.
- If the question refers to an earlier turn, such as "break that down by month" or
  "same for premium customers", start from that turn's SQL. Keep its metric definitions
  unchanged and change only what the user asked for. Set "builds_on_previous" to true.
  Otherwise set it to false.
- When a chart would help, add an optional "chart" object to the sql reply:
{{"type": "bar" | "line" | "pie", "x": "<result column>", "y": ["<result column>"],
"title": "..."}}. Use "line" for time series, "bar" for category comparison, and
"pie" only for a few parts of a whole. Omit "chart" when no chart fits.
- This is PostgreSQL 16. Use string_agg(expr, ', ') instead of GROUP_CONCAT.
  Use ILIKE for case-insensitive matches. Use double quotes for identifiers, never backticks.
- Table and column names that are reserved words or mixed case must be double-quoted.
  Example: SELECT COUNT(*) FROM "user".
- Use only the columns listed in the schema. Before answering, check each column
  and table name against the schema block.
- For questions about tables or columns, answer from the schema block directly
  with an SQL query over the business tables only, never information_schema.
  - Before writing sql, think through the tables, joins, and filters needed.
    Keep this reasoning out of the JSON; output only the JSON object.

Examples:

{_EXAMPLE_TEXT}
"""


def format_history(turns: Sequence[Turn]) -> str:
    """Render prior turns as text for the prompt. Rows are never included.

    Args:
        turns: Answered turns, oldest first.

    Returns:
        One block per turn, separated by blank lines.
    """
    blocks = [
        f"Turn {number}\nQuestion: {turn.question}\nSQL: {turn.sql}\n"
        f"Columns: {', '.join(turn.columns)}\nRows returned: {turn.row_count}"
        for number, turn in enumerate(turns, start=1)
    ]
    return "\n\n".join(blocks)


def build_user_prompt(
    question: str,
    schema_text: str,
    today: date,
    correction: str | None = None,
    clarifications: Sequence[str] = (),
    history: Sequence[Turn] = (),
) -> str:
    """Assemble the per-question message.

    Args:
        question: The user's natural-language question.
        schema_text: The rendered schema from `render_schema`.
        today: The reference date used to resolve relative periods.
        correction: Feedback from a previous failed attempt, or None on the first try.
        clarifications: The user's earlier answers to clarifying questions in this session.
        history: Prior turns in this session, oldest first.

    Returns:
        The user message to send alongside `SYSTEM_PROMPT`.
    """
    base = (
        f"Reference date: {today.isoformat()}\n\nSchema:\n{schema_text}\n\nQuestion: {question}\n\n"
    )
    if clarifications:
        notes = "\n".join(f"- {note}" for note in clarifications)
        base += f"User clarifications (authoritative, do not ask again):\n{notes}\n\n"
    if history:
        base += f"Previous turns in this session (oldest first):\n{format_history(history)}\n\n"
    if correction:
        base += f"{correction}\n\n"
    return base + "Return the JSON object only."
