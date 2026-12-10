"""Runtime settings, read once from environment variables.

No other module reads `os.environ`. Tests can construct a `Settings` object
directly, which keeps them free of hidden global state.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from querylens.safety.policy import Policy

DEFAULT_RO_DSN = "postgresql://querylens_ro:querylens_ro@localhost:5434/sample_business"
DEFAULT_MODEL = "claude-sonnet-5-5"

#: Columns whose few distinct values are shown to the model. Sampling leaks
#: data into prompts, so this list is an explicit allowlist, not a heuristic.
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
        model: The Claude model identifier used for generation.
        databases: Map of database id to DSN, used by the API's `database_id`.
        policy: Safety limits applied to every query.
        sample_allowlist: Columns that may be sampled into the schema prompt.
    """

    readonly_dsn: str = DEFAULT_RO_DSN
    model: str = DEFAULT_MODEL
    databases: dict[str, str] = field(default_factory=dict)
    policy: Policy = field(default_factory=Policy)
    sample_allowlist: tuple[tuple[str, str], ...] = DEFAULT_SAMPLE_ALLOWLIST


def load_settings() -> Settings:
    """Build `Settings` from environment variables with sensible defaults.

    Recognized variables: ``QUERYLENS_RO_DSN`` and ``QUERYLENS_MODEL``. The
    Anthropic SDK separately reads ``ANTHROPIC_API_KEY``.

    Returns:
        A populated `Settings` instance.
    """
    ro_dsn = os.environ.get("QUERYLENS_RO_DSN", DEFAULT_RO_DSN)
    return Settings(
        readonly_dsn=ro_dsn,
        model=os.environ.get("QUERYLENS_MODEL", DEFAULT_MODEL),
        databases={"sample": ro_dsn},
    )
