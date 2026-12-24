import pytest

from app.core.config import (
    CorsNotConfiguredError,
    InsecureSecretsError,
    Settings,
    validate_cors_configured,
    validate_secrets_configured,
)


def _settings(**overrides) -> Settings:
    defaults = dict(environment="development")
    defaults.update(overrides)
    # `_env_file=None` isola do `.env`/`backend/.env` reais de desenvolvimento
    # (ver Settings.model_config) — sem isto, um `backend/.env` de verdade já
    # configurado localmente (comum neste projeto) mascararia os testes de
    # "ainda está no valor padrão", porque o valor real do arquivo venceria o
    # default do campo antes mesmo do teste poder observá-lo.
    return Settings(_env_file=None, **defaults)


def test_validate_cors_passes_in_development_with_default_origins(monkeypatch):
    monkeypatch.setattr("app.core.config.get_settings", lambda: _settings(environment="development"))
    validate_cors_configured()


def test_validate_cors_rejects_default_origins_outside_development(monkeypatch):
    monkeypatch.setattr("app.core.config.get_settings", lambda: _settings(environment="production"))
    with pytest.raises(CorsNotConfiguredError):
        validate_cors_configured()


def test_validate_cors_passes_outside_development_with_real_origin_configured(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(environment="production", cors_allow_origins=["https://app.smartbudget.example"]),
    )
    validate_cors_configured()


def test_validate_secrets_passes_in_development_with_default_values(monkeypatch):
    monkeypatch.setattr("app.core.config.get_settings", lambda: _settings(environment="development"))
    validate_secrets_configured()


def test_validate_secrets_rejects_default_secret_key_outside_development(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(environment="production", rls_app_password="uma-senha-real-qualquer"),
    )
    with pytest.raises(InsecureSecretsError):
        validate_secrets_configured()


def test_validate_secrets_rejects_default_rls_app_password_outside_development(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(environment="production", secret_key="uma-chave-real-qualquer"),
    )
    with pytest.raises(InsecureSecretsError):
        validate_secrets_configured()


def test_validate_secrets_passes_outside_development_with_real_values_configured(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(
            environment="production",
            secret_key="uma-chave-real-qualquer",
            rls_app_password="uma-senha-real-qualquer",
        ),
    )
    validate_secrets_configured()
