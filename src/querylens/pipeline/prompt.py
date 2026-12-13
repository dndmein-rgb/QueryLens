"""Prompt construction for SQL generation and clarification.

The system prompt holds rules and examples, which stay constant. The user
message holds the reference date, schema, prior user clarifications, and the
question, which change per call.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date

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
)

_EXAMPLE_TEXT = "\n\n".join(
    f"Question: {question}\nOutput: {json.dumps(answer)}" for question, answer in EXAMPLES
)

SYSTEM_PROMPT = f"""You translate business questions into one PostgreSQL SELECT query,
or into one clarifying question when the question cannot be answered safely as asked.

Rules:
- Return ONLY one JSON object, in one of two shapes:
  {{"kind": "sql", "sql": "...", "explanation": "...", "assumptions": [...]}}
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
- If the user has already answered clarifications below, follow those answers and do not ask again.

Examples:

{_EXAMPLE_TEXT}
"""


def build_user_prompt(
    question: str,
    schema_text: str,
    today: date,
    correction: str | None = None,
    clarifications: Sequence[str] = (),
) -> str:
    """Assemble the per-question message.

    Args:
        question: The user's natural-language question.
        schema_text: The rendered schema from `render_schema`.
        today: The reference date used to resolve relative periods.
        correction: Feedback from a previous failed attempt, or None on the first try.
        clarifications: The user's earlier answers to clarifying questions in this session.

    Returns:
        The user message to send alongside `SYSTEM_PROMPT`.
    """
    base = (
        f"Reference date: {today.isoformat()}\n\nSchema:\n{schema_text}\n\nQuestion: {question}\n\n"
    )
    if clarifications:
        notes = "\n".join(f"- {note}" for note in clarifications)
        base += f"User clarifications (authoritative, do not ask again):\n{notes}\n\n"
    if correction:
        base += f"{correction}\n\n"
    return base + "Return the JSON object only."
