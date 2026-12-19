"""Language-model interface, backed by LangChain chat models.

The pipeline depends only on the `LLM` protocol. `LangChainLLM` adapts any
LangChain `BaseChatModel` to that protocol, and `build_llm` constructs the
Groq or Gemini chat model from environment variables. Because the chat models
are LangChain objects, LangSmith tracing works without extra code when enabled.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import SecretStr

from querylens.observability import tracer

#: The providers this project supports.
Provider = Literal["groq", "gemini"]

PROVIDER_KEY_ENV: dict[Provider, str] = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

#: Retries on rate limits and transient 5xx errors, with exponential backoff.
MAX_RETRIES = 6


class LLMError(Exception):
    """The model call failed or returned an unusable reply."""


@dataclass(frozen=True)
class LLMResponse:
    """One completion from a model.

    Attributes:
        text: The reply text.
        input_tokens: Prompt tokens, as reported by the provider. Zero if not reported.
        output_tokens: Completion tokens, as reported by the provider. Zero if not reported.
    """

    text: str
    input_tokens: int
    output_tokens: int


class LLM(Protocol):
    """The interface the pipeline depends on."""

    def complete(
        self,
        system: str,
        user: str,
        metadata: Mapping[str, str | int] | None = None,
    ) -> LLMResponse:
        """Send a system and user prompt and return the model's reply.

        Args:
            system: Instructions that stay constant across questions.
            user: The per-question content.
            metadata: Labels attached to the trace and span, such as the prompt
                version and attempt number. Optional.

        Returns:
            The reply and its token usage.
        """
        ...


def _text_of(content: str | Sequence[str | Mapping[str, object]]) -> str:
    """Extract the text from a LangChain message's content."""
    if isinstance(content, str):
        return content

    pieces: list[str] = []
    for part in content:
        if isinstance(part, str):
            pieces.append(part)
        elif part.get("type") == "text" and isinstance(part.get("text"), str):
            pieces.append(str(part["text"]))
    text = "".join(pieces)
    if not text:
        raise LLMError("chat model returned no text content")
    return text


class LangChainLLM:
    """Adapts a LangChain chat model to the `LLM` protocol.

    Args:
        chat_model: A configured chat model.
        model_name: Recorded on spans and traces. Not sent to the provider.
    """

    def __init__(self, chat_model: BaseChatModel, model_name: str = "unknown") -> None:
        self._chat = chat_model
        self._model_name = model_name

    def complete(
        self,
        system: str,
        user: str,
        metadata: Mapping[str, str | int] | None = None,
    ) -> LLMResponse:
        """Invoke the chat model, traced with a span and LangSmith metadata."""
        labels: dict[str, str | int] = dict(metadata or {})
        labels.setdefault("model", self._model_name)

        with tracer().start_as_current_span("llm.complete") as span:
            for key, value in labels.items():
                span.set_attribute(f"llm.{key}", value)

            reply = self._chat.invoke(
                [SystemMessage(content=system), HumanMessage(content=user)],
                config={
                    "metadata": labels,
                    "tags": [str(labels.get("stage", "llm"))],
                },
            )
            usage = reply.usage_metadata
            input_tokens = usage["input_tokens"] if usage else 0
            output_tokens = usage["output_tokens"] if usage else 0
            span.set_attribute("llm.input_tokens", input_tokens)
            span.set_attribute("llm.output_tokens", output_tokens)

            return LLMResponse(
                text=_text_of(reply.content),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )


def _require_env(name: str) -> str:
    """Return an environment variable's value, or fail with its name."""
    value = os.environ.get(name, "")
    if not value:
        raise LLMError(f"{name} is not set")
    return value


def build_llm(
    provider: Provider,
    model: str,
    max_tokens: int = 1024,
    json_mode: bool = True,
) -> LangChainLLM:
    """Create the configured chat model and wrap it for the pipeline."""
    key_env = PROVIDER_KEY_ENV[provider]
    api_key = SecretStr(_require_env(key_env))

    chat: BaseChatModel
    if provider == "groq":
        model_kwargs: dict[str, object] = (
            {"response_format": {"type": "json_object"}} if json_mode else {}
        )
        chat = ChatGroq(
            model=model,
            api_key=api_key,
            temperature=0.0,
            max_tokens=max_tokens,
            max_retries=MAX_RETRIES,
            model_kwargs=model_kwargs,
        )
    else:
        chat = ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            temperature=0.0,
            max_tokens=max_tokens,
            max_retries=MAX_RETRIES,
            response_mime_type="application/json" if json_mode else "text/plain",
        )
    return LangChainLLM(chat, model_name=f"{provider}/{model}")


@dataclass
class ScriptedLLM:
    """A test double that returns canned responses in order.

    When only one reply is left it repeats. An empty script returns ``"{}"``.
    Every call, including its metadata, is recorded in `calls`.
    """

    responses: list[str]
    calls: list[tuple[str, str]] = field(default_factory=list)
    metadata: list[Mapping[str, str | int] | None] = field(default_factory=list)

    def complete(
        self,
        system: str,
        user: str,
        metadata: Mapping[str, str | int] | None = None,
    ) -> LLMResponse:
        """Record the call and return the next scripted reply."""
        self.calls.append((system, user))
        self.metadata.append(metadata)
        if len(self.responses) > 1:
            text = self.responses.pop(0)
        elif self.responses:
            text = self.responses[0]
        else:
            text = "{}"
        return LLMResponse(text=text, input_tokens=0, output_tokens=0)
