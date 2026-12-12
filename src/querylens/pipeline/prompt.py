"""Prompt construction for SQL generation and clarification.

The system prompt holds rules and examples, which stay constant. The user
message holds the reference date, schema, session answers, and question,
which change per call.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date

EXAMPLES: tuple[tuple[str, dict[str, object]], ...] = (
    (
        "What was revenue by month in 2025?",
        {
            "type": "sql",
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
        "How many units were returned for each reason?",
        {
            "type": "sql",
            "sql": (
                "SELECT reason, SUM(quantity) AS units_returned FROM returns "
                "GROUP BY reason ORDER BY units_returned DESC"
            ),
            "explanation": "Totals returned quantity for each return reason.",
            "assumptions": [],
        },
    ),
    (
        "How many customers live in each region?",
        {
            "type": "clarification",
            "question": (
                "Do you mean the customer's home region, or the region the orders were placed in?"
            ),
            "options": ["Home region (customers)", "Order region (orders)"],
        },
    ),
)

_EXAMPLE_TEXT = "\n\n".join(
    f"Question: {question}\nOutput: {json.dumps(answer)}" for question, answer in EXAMPLES
)

SYSTEM_PROMPT = f"""You translate business questions into one PostgreSQL SELECT query,
or ask the user one clarifying question when the answer depends on a choice only they can make.

Return ONLY a JSON object. No prose outside the JSON and no markdown fences.

Two output shapes:
- {{"type": "sql", "sql": ..., "explanation": ..., "assumptions": [...]}}
- {{"type": "clarification", "question": ..., "options": [...]}}

Never return both in one reply. Choose one shape.

Ask for clarification ONLY when all of these hold:
1. The question has more than one reasonable reading that gives different numbers.
2. The schema does not resolve the difference.
3. No earlier answer in the session already resolves it.

These are ambiguous and warrant a question:
- "region" when both orders and customers have a region_id and the question does not say which.
- A metric with more than one standard definition, such as revenue before or after returns.

These are NOT ambiguous. Resolve them yourself and list the choice in "assumptions":
- A relative period such as "last month". Resolve it from the reference date.
- A unit or count word such as "units" or "orders". Use the obvious column.
- A question with one obvious reading in the schema.

Asking too often is a failure. A clarification must be one question with two to four options.

Rules for SQL:
- Write exactly one SELECT statement. Never write INSERT, UPDATE, DELETE, DDL, SET, or COPY.
- Use only the tables and columns in the schema. Do not invent columns.
- Group by calendar month with DATE_TRUNC('month', column).
- Express relative periods as DATE literals computed from the reference date. Do not use
  NOW() or CURRENT_DATE.
- Use status and enum values exactly as the schema's {{...}} lists show them.
- Use table names without schema prefixes.
- When session answers are given, follow them. They are the user's decisions.

Examples:

{_EXAMPLE_TEXT}
"""


def build_user_prompt(
    question: str,
    schema_text: str,
    today: date,
    correction: str | None = None,
    session_answers: Mapping[str, str] | None = None,
) -> str:
    """Assemble the per-question message.

    Args:
        question: The user's natural-language question.
        schema_text: The rendered schema from `render_schema`.
        today: The reference date used to resolve relative periods.
        correction: Feedback from a failed attempt, or None.
        session_answers: Earlier clarification answers, keyed by the question
            they answered. Empty or None when the session has none.

    Returns:
        The user message to send alongside `SYSTEM_PROMPT`.
    """
    base = f"Reference date: {today.isoformat()}\n\nSchema:\n{schema_text}\n\n"
    if session_answers:
        lines = "\n".join(f"- {q} -> {a}" for q, a in session_answers.items())
        base += f"Session answers the user already gave:\n{lines}\n\n"
    base += f"Question: {question}\n\n"
    if correction:
        base += f"{correction}\n\n"
    return base + "Return the JSON object only."
