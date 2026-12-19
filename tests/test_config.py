import pytest

from querylens import config
from querylens.config import load_settings


@pytest.fixture(autouse=True)
def _no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's .env out of config tests."""
    monkeypatch.setattr(config, "_load_env_file", lambda: None)


def test_encryption_key_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUERYLENS_ENCRYPTION_KEY", "k" * 32)
    assert load_settings().encryption_key == "k" * 32


def test_missing_encryption_key_defaults_to_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUERYLENS_ENCRYPTION_KEY", raising=False)
    assert load_settings().encryption_key == ""


def test_pool_size_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUERYLENS_DB_POOL_MAX", "0")
    with pytest.raises(ValueError):
        load_settings()
