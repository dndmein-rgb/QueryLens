"""Runtime settings, read once from environment variables.

No other module reads `os.environ`. Tests construct a `Settings` object
directly, which keeps them free of hidden global state.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from querylens.llm import Provider
from querylens.safety.policy import Policy

DEFAULT_RO_DSN = "postgresql://querylens_ro:querylens_ro@localhost:5434/sample_business"
DEFAULT_PROVIDER: Provider = "groq"


def _load_env_file() -> None:
    """Load variables from the project's .env file, if present.

    Existing environment variables win, so a value set in the shell still
    overrides the file. The file is looked up from this module's location, so
    it works from any working directory.
    """
    project_root = Path(__file__).resolve().parents[2]
    load_dotenv(project_root / ".env", override=False)


#: Default model per provider. Override with QUERYLENS_MODEL. Check the provider's
#: model list, since model names change over time.
DEFAULT_MODELS: dict[Provider, str] = {
    "groq": "openai/gpt-oss-20b",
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
        databases: Map of database id to DSN for built-in databases.
        policy: Safety limits applied to every query.
        sample_allowlist: Columns that may be sampled into the schema prompt.
        eval_delay_s: Seconds to pause between eval cases, to respect rate limits.
        redis_url: Redis connection URL, or None when Redis is not used.
        cors_origins: Browser origins allowed to call the API.
        jwt_secret: HMAC key for access tokens. Must be at least 32 bytes.
        auth_dsn: Connection string for the application database (users, tokens, audit).
        cookie_secure: Send the refresh cookie only over HTTPS.
        encryption_key: Key material for encrypting registered database credentials.
        db_pool_min: Minimum connections kept open per database pool.
        db_pool_max: Maximum connections per database pool.
        db_pool_timeout_s: Seconds to wait for a free connection before failing.
        daily_token_cap: Tokens allowed per UTC day across all questions.
    """

    readonly_dsn: str = DEFAULT_RO_DSN
    provider: Provider = DEFAULT_PROVIDER
    model: str = DEFAULT_MODELS[DEFAULT_PROVIDER]
    databases: dict[str, str] = field(default_factory=dict)
    policy: Policy = field(default_factory=Policy)
    sample_allowlist: tuple[tuple[str, str], ...] = DEFAULT_SAMPLE_ALLOWLIST
    eval_delay_s: float = 0.0
    redis_url: str | None = None
    cors_origins: tuple[str, ...] = ("http://localhost:3000",)
    jwt_secret: str = ""
    auth_dsn: str = ""
    cookie_secure: bool = True
    encryption_key: str = ""
    db_pool_min: int = 1
    db_pool_max: int = 5
    db_pool_timeout_s: float = 5.0
    daily_token_cap: int = 200_000
    checkpoint_dsn: str = ""


def _parse_provider(raw: str) -> Provider:
    """Narrow an environment string to a `Provider`.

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


def _parse_origins(raw: str) -> tuple[str, ...]:
    """Split a comma-separated list of allowed browser origins."""
    return tuple(origin.strip() for origin in raw.split(",") if origin.strip())


def _parse_delay(raw: str) -> float:
    """Parse the eval pause, rejecting negative or non-numeric values.

    Args:
        raw: The value of ``QUERYLENS_EVAL_DELAY_S``.

    Returns:
        A non-negative number of seconds.

    Raises:
        ValueError: If the value is not a non-negative number.
    """
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"QUERYLENS_EVAL_DELAY_S must be a number, got {raw!r}") from exc
    if value < 0:
        raise ValueError("QUERYLENS_EVAL_DELAY_S must not be negative")
    return value


def _parse_positive_int(name: str, raw: str) -> int:
    """Parse an environment value that must be a positive integer."""
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


def load_settings() -> Settings:
    """Build Settings from environment variables, after loading .env."""
    _load_env_file()
    ro_dsn = os.environ.get("QUERYLENS_RO_DSN", DEFAULT_RO_DSN)
    provider = _parse_provider(os.environ.get("QUERYLENS_PROVIDER", DEFAULT_PROVIDER))
    encryption_key = os.environ.get("QUERYLENS_ENCRYPTION_KEY", "")
    jwt_secret = os.environ.get("QUERYLENS_JWT_SECRET", "")
    auth_dsn = os.environ.get("QUERYLENS_AUTH_DSN", "")
    cookie_secure = os.environ.get("QUERYLENS_COOKIE_SECURE", "1") != "0"
    checkpoint_dsn = os.environ.get("QUERYLENS_CHECKPOINT_DSN", "")

    return Settings(
        readonly_dsn=ro_dsn,
        provider=provider,
        model=os.environ.get("QUERYLENS_MODEL", DEFAULT_MODELS[provider]),
        databases={"sample": ro_dsn},
        eval_delay_s=_parse_delay(os.environ.get("QUERYLENS_EVAL_DELAY_S", "0")),
        redis_url=os.environ.get("QUERYLENS_REDIS_URL") or None,
        cors_origins=_parse_origins(
            os.environ.get("QUERYLENS_CORS_ORIGINS", "http://localhost:3000")
        ),
        jwt_secret=jwt_secret,
        auth_dsn=auth_dsn,
        cookie_secure=cookie_secure,
        encryption_key=encryption_key,
        db_pool_min=_parse_positive_int(
            "QUERYLENS_DB_POOL_MIN", os.environ.get("QUERYLENS_DB_POOL_MIN", "1")
        ),
        db_pool_max=_parse_positive_int(
            "QUERYLENS_DB_POOL_MAX", os.environ.get("QUERYLENS_DB_POOL_MAX", "5")
        ),
        db_pool_timeout_s=float(os.environ.get("QUERYLENS_DB_POOL_TIMEOUT_S", "5")),
        daily_token_cap=_parse_positive_int(
            "QUERYLENS_DAILY_TOKEN_CAP", os.environ.get("QUERYLENS_DAILY_TOKEN_CAP", "200000")
        ),
        checkpoint_dsn=checkpoint_dsn,
    )
