"""The structured output the model must produce, and the parser that enforces it.

A reply is one of two kinds, selected by the ``kind`` field:

- ``sql``: a query to validate and execute.
- ``clarify``: one question for the user, with a few options. Never runs SQL.

Parsing is a validation step. A malformed reply raises `GenerationError`
before anything reaches the validator or the database.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticValidationError

#: Upper bound on the options offered with a clarifying question.
MAX_OPTIONS = 4


class GenerationError(Exception):
    """The model's reply could not be turned into a valid reply object."""


class GeneratedQuery(BaseModel):
    """A reply that carries SQL.

    Attributes:
        kind: Always ``"sql"``. Defaults to it, so replies without the field still parse.
        sql: The SQL the model wrote. Not yet trusted: it still goes through the validator.
        explanation: A short plain-English description of what the query does.
        assumptions: Every interpretation the model made.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["sql"] = "sql"
    sql: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    assumptions: list[str] = Field(default_factory=list)
    builds_on_previous: bool = False
    chart: dict[str, object] | None = None


class Clarification(BaseModel):
    """A reply that asks the user one question instead of answering.

    Attributes:
        kind: Always ``"clarify"``.
        question: The single question to show the user.
        options: Short answers the user can pick from. Two to four.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["clarify"]
    question: str = Field(min_length=1, max_length=300)
    options: list[str] = Field(default_factory=list, max_length=MAX_OPTIONS)


def parse_reply(raw: str) -> GeneratedQuery | Clarification:
    """Extract and validate the reply object from a model response.

    Models sometimes add prose or code fences around JSON. We take the span
    from the first ``{`` to the last ``}`` and parse that, then dispatch on
    ``kind``.

    Args:
        raw: The model's full reply text.

    Returns:
        A `GeneratedQuery` or a `Clarification`.

    Raises:
        GenerationError: If no object is found, the JSON is invalid, the kind
            is unknown, or the object fails its schema.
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

    kind = payload.get("kind", "sql")
    try:
        if kind == "sql":
            return GeneratedQuery.model_validate(payload)
        if kind == "clarify":
            return Clarification.model_validate(payload)
    except PydanticValidationError as exc:
        raise GenerationError(f"model output failed schema validation: {exc}") from exc
    raise GenerationError(f"unknown reply kind {kind!r}")
