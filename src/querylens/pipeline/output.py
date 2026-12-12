"""The structured output the model must produce, and the parser that enforces it.

The model returns one of two shapes: SQL to execute, or a clarifying question.
A Pydantic discriminated union on ``type`` makes the two mutually exclusive.
Parsing is a validation step, so a malformed response raises `GenerationError`
before any SQL reaches the validator.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError


class GenerationError(Exception):
    """The model's reply could not be turned into a valid output."""


class SqlAnswer(BaseModel):
    """The model's SQL for a question it could answer.

    Attributes:
        type: Always ``"sql"``. Selects this branch of the union.
        sql: The SQL the model wrote. Not yet trusted: it still goes through the validator.
        explanation: A short plain-English description of what the query does.
        assumptions: Every interpretation the model made.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["sql"]
    sql: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    assumptions: list[str] = Field(default_factory=list)


class Clarification(BaseModel):
    """A question the model needs the user to answer before it can write SQL.

    Attributes:
        type: Always ``"clarification"``. Selects this branch of the union.
        question: One short question for the user.
        options: Suggested answers the user can pick from. Two to four.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["clarification"]
    question: str = Field(min_length=1)
    options: list[str] = Field(min_length=2, max_length=4)


ModelOutput = Annotated[SqlAnswer | Clarification, Field(discriminator="type")]
_OUTPUT_ADAPTER: TypeAdapter[SqlAnswer | Clarification] = TypeAdapter(ModelOutput)


def parse_output(raw: str) -> SqlAnswer | Clarification:
    """Extract and validate the JSON object from a model reply.

    A reply without a ``type`` key is treated as SQL, because that is the
    common case and older replies omit it. A reply with ``type`` set to
    ``clarification`` is parsed as a clarification.

    Args:
        raw: The model's full reply text.

    Returns:
        A validated `SqlAnswer` or `Clarification`.

    Raises:
        GenerationError: If no JSON object is found or it fails the schema.
    """
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        raise GenerationError("no JSON object found in model response")
    try:
        payload = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise GenerationError(f"model output is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise GenerationError("model output is not a JSON object")
    if "type" not in payload:
        payload["type"] = "sql"
    try:
        if payload["type"] == "clarification":
            return Clarification.model_validate(payload)
        return SqlAnswer.model_validate(payload)
    except PydanticValidationError as exc:
        raise GenerationError(f"model output failed schema validation: {exc}") from exc
