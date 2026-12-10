"""The structured output the model must produce, and the parser that enforces it.

Parsing is a validation step. A malformed response raises `GenerationError`
here, before any SQL reaches the validator.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticValidationError


class GenerationError(Exception):
    """The model's reply could not be turned into a `GeneratedQuery`."""


class GeneratedQuery(BaseModel):
    """What the model returns for one question.

    Attributes:
        sql: The SQL the model wrote. Not yet trusted: it still goes through the validator.
        explanation: A short plain-English description of what the query does.
        assumptions: Every interpretation the model made, such as "revenue means payments".
    """

    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    assumptions: list[str] = Field(default_factory=list)


def parse_generated(raw: str) -> GeneratedQuery:
    """Extract and validate the JSON object from a model reply.

    Models sometimes add prose or code fences around JSON. We take the span
    from the first ``{`` to the last ``}`` and parse that. This is more
    tolerant than requiring the reply to be pure JSON, and it fails loudly
    when the span is not valid.

    Args:
        raw: The model's full reply text.

    Returns:
        A validated `GeneratedQuery`.

    Raises:
        GenerationError: If no JSON object is found or it fails the schema.
    """
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        raise GenerationError("no JSON object found in model response")
    try:
        return GeneratedQuery.model_validate_json(raw[start : end + 1])
    except PydanticValidationError as exc:
        raise GenerationError(f"model output failed schema validation: {exc}") from exc
