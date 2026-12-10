"""Runtime settings, read once from environment variables.

No other module reads `os.environ`. Tests construct a `Settings` object
directly, which keeps them free of hidden global state.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from querylens.llm import Provider
from querylens.safety.policy import Policy

DEFAULT_RO_DSN = "postgresql://querylens_ro:querylens_ro@localhost:5434/sample_business"
DEFAULT_PROVIDER: Provider = "groq"

#: Default model per provider. Override with QUERYLENS_MODEL. Check the provider's
#: model list, since model names change over time.
DEFAULT_MODELS: dict[Provider, str] = {
    "groq": "llama-3.3-70b-versatile",
    "gemini": "gemini-2.5-flash",
}

#: Columns whose few distinct values are shown to the model. Sampling leaks
#: data into prompts, so this is an explicit allowlist, not a heuristic.
DEFAULT_SAMPLE_ALLOWLIST: tuple[tuple[str, str], ...] = (
    ("orders", "status"),
    ("orders", "channel"),
    ("payments", "method"),
    ("returns", "reason"),
    ("customers", "tier"),
)


@dataclass(frozen=True)
class Settings:
    """Everything the application needs to run.

    Attributes:
        readonly_dsn: Connection string for the read-only role.
        provider: The LLM provider, ``"groq"`` or ``"gemini"``.
        model: The model identifier for that provider.
        databases: Map of database id to DSN, used by the API's `database_id`.
        policy: Safety limits applied to every query.
        sample_allowlist: Columns that may be sampled into the schema prompt.
    """

    readonly_dsn: str = DEFAULT_RO_DSN
    provider: Provider = DEFAULT_PROVIDER
    model: str = DEFAULT_MODELS[DEFAULT_PROVIDER]
    databases: dict[str, str] = field(default_factory=dict)
    policy: Policy = field(default_factory=Policy)
    sample_allowlist: tuple[tuple[str, str], ...] = DEFAULT_SAMPLE_ALLOWLIST


def _parse_provider(raw: str) -> Provider:
    """Narrow an environment string to a `Provider`.

    Explicit comparisons narrow the type for the checker. A membership test
    would not.

    Args:
        raw: The value of ``QUERYLENS_PROVIDER``.

    Returns:
        The matching provider.

    Raises:
        ValueError: If the value is not a supported provider.
    """
    if raw == "groq":
        return "groq"
    if raw == "gemini":
        return "gemini"
    raise ValueError(f"QUERYLENS_PROVIDER must be 'groq' or 'gemini', got {raw!r}")


def load_settings() -> Settings:
    """Build `Settings` from environment variables with defaults.

    Recognized variables: ``QUERYLENS_RO_DSN``, ``QUERYLENS_PROVIDER``,
    ``QUERYLENS_MODEL``. The API key comes from ``GROQ_API_KEY`` or
    ``GEMINI_API_KEY`` and is read when the LLM is built.

    Returns:
        A populated `Settings` instance.

    Raises:
        ValueError: If ``QUERYLENS_PROVIDER`` is not supported.
    """
    ro_dsn = os.environ.get("QUERYLENS_RO_DSN", DEFAULT_RO_DSN)
    provider = _parse_provider(os.environ.get("QUERYLENS_PROVIDER", DEFAULT_PROVIDER))
    return Settings(
        readonly_dsn=ro_dsn,
        provider=provider,
        model=os.environ.get("QUERYLENS_MODEL", DEFAULT_MODELS[provider]),
        databases={"sample": ro_dsn},
    )
