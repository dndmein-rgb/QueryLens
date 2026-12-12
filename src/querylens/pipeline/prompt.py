"""Prompt construction for SQL generation.

The system prompt holds rules and examples, which stay constant. The user
message holds the reference date, schema, and question, which change per call.
"""

from __future__ import annotations

import json
from datetime import date

#: Worked examples. Each one targets a failure mode we expect: the cancelled-order
#: trap, the month-grouping convention, and the exact enum spelling.
EXAMPLES: tuple[tuple[str, dict[str, object]], ...] = (
    (
        "What was revenue by month in 2025?",
        {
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
            "sql": (
                "SELECT reason, SUM(quantity) AS units_returned FROM returns "
                "GROUP BY reason ORDER BY units_returned DESC"
            ),
            "explanation": "Totals returned quantity for each return reason.",
            "assumptions": [],
        },
    ),
)

_EXAMPLE_TEXT = "\n\n".join(
    f"Question: {question}\nOutput: {json.dumps(answer)}" for question, answer in EXAMPLES
)

SYSTEM_PROMPT = f"""You translate business questions into one PostgreSQL SELECT query.

Rules:
- Return ONLY a JSON object with the keys "sql", "explanation", and "assumptions".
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

Examples:

{_EXAMPLE_TEXT}
"""


def build_user_prompt(
    question: str,
    schema_text: str,
    today: date,
    correction: str | None = None,
) -> str:
    """Assemble the per-question message, with an optional correction from a failed attempt.

    Args:
        question: The user's natural-language question.
        schema_text: The rendered schema from `render_schema`.
        today: The reference date used to resolve relative periods.
        correction: Feedback from a previous failed attempt, or None on the first try.

    Returns:
        The user message to send alongside `SYSTEM_PROMPT`.
    """
    base = (
        f"Reference date: {today.isoformat()}\n\nSchema:\n{schema_text}\n\nQuestion: {question}\n\n"
    )
    if correction:
        base += f"{correction}\n\n"
    return base + "Return the JSON object only."
