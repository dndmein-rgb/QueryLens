"""Exception types and rule codes for the safety pipeline.

Typed errors let the caller decide what to do. A `validation` failure should
not be retried with the same SQL, while a `timeout` may be worth reporting
differently. Phase 2's correction loop depends on these categories.
"""

from __future__ import annotations

from enum import StrEnum


class RuleCode(StrEnum):
    """Stable identifiers for each validation rule, used in logs and evals."""

    EMPTY = "empty"
    PARSE_ERROR = "parse_error"
    NOT_SINGLE_STATEMENT = "not_single_statement"
    NOT_SELECT = "not_select"
    FORBIDDEN_NODE = "forbidden_node"
    TABLE_NOT_ALLOWED = "table_not_allowed"
    FUNCTION_DENIED = "function_denied"
    FUNCTION_NOT_ALLOWED = "function_not_allowed"


class ValidationError(Exception):
    """Raised when SQL breaks a safety rule. The query must not run.

    Attributes:
        rule: The rule that rejected the query.
        message: A human-readable explanation, safe to show to the model
            in a correction prompt in Phase 2.
    """

    def __init__(self, rule: RuleCode, message: str) -> None:
        super().__init__(message)
        self.rule = rule
        self.message = message


class ExecutionError(Exception):
    """Raised when a validated query fails at or after execution.

    Attributes:
        category: One of ``timeout``, ``permission``, ``syntax``, ``database``,
            or ``cost``. Phase 2 uses this to choose a retry strategy.
        message: The database or cost message.
    """

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category
        self.message = message


class CostRejected(ExecutionError):
    """Raised when the planner's estimated cost exceeds the policy ceiling."""

    def __init__(self, estimated: float, limit: float) -> None:
        super().__init__(
            "cost",
            f"estimated cost {estimated:,.0f} exceeds limit {limit:,.0f}",
        )
