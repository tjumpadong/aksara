import pytest
from pydantic import ValidationError

from aksara.config import Settings


def test_settings_read_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_NAME", "aksara-test")
    monkeypatch.setenv("APP_ENV", "staging")

    settings = Settings(_env_file=None)

    assert settings.app_name == "aksara-test"
    assert settings.app_env == "staging"


def test_settings_reject_unknown_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "unknown")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_keep_database_credentials_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://aksara:local-secret@localhost:5432/aksara")

    settings = Settings(_env_file=None)

    assert settings.database_url is not None
    assert "local-secret" not in repr(settings.database_url)
    assert settings.database_url.get_secret_value().startswith("postgresql://")


def test_settings_ignore_empty_optional_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "")

    settings = Settings(_env_file=None)

    assert settings.azure_openai_endpoint is None
