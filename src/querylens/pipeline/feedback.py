"""Build the feedback message that tells the model what went wrong."""

from __future__ import annotations


def correction_message(category: str, failed_sql: str | None, detail: str) -> str:
    """Describe a failed attempt so the model can fix it.

    Args:
        category: The error category of the failure.
        failed_sql: The SQL that failed, if any was produced.
        detail: The error text from the failing stage.

    Returns:
        A short instruction appended to the next user prompt.
    """
    if category == "cost":
        hint = "The query is too expensive. Add a tighter date range or a filter."
    elif category == "validation":
        hint = "The query broke a safety rule. Use only SELECT on the listed tables."
    elif category == "generation":
        hint = "Return only the JSON object with sql, explanation, and assumptions."
    else:
        hint = "The database rejected the query. Fix the error and keep the same intent."

    sql_part = f"\nPrevious SQL:\n{failed_sql}" if failed_sql else ""
    return f"Your previous attempt failed.\n{hint}\nError: {detail}{sql_part}"
