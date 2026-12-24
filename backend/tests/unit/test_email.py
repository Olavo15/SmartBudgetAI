import logging

import pytest

from app.core.config import Settings
from app.core.email import (
    EmailProviderNotConfiguredError,
    send_password_reset_email,
    validate_email_provider_configured,
)


def _settings(**overrides) -> Settings:
    defaults = dict(environment="development", smtp_host=None, smtp_from_address=None)
    defaults.update(overrides)
    return Settings(**defaults)


def test_validate_passes_in_development_without_smtp(monkeypatch):
    monkeypatch.setattr("app.core.email.get_settings", lambda: _settings(environment="development"))
    validate_email_provider_configured()


def test_validate_rejects_missing_smtp_outside_development(monkeypatch):
    monkeypatch.setattr("app.core.email.get_settings", lambda: _settings(environment="production"))
    with pytest.raises(EmailProviderNotConfiguredError):
        validate_email_provider_configured()


def test_validate_passes_outside_development_with_smtp_configured(monkeypatch):
    monkeypatch.setattr(
        "app.core.email.get_settings",
        lambda: _settings(environment="production", smtp_host="smtp.example.com", smtp_from_address="no-reply@example.com"),
    )
    validate_email_provider_configured()


@pytest.mark.asyncio
async def test_send_without_smtp_configured_never_logs_the_token(monkeypatch, caplog):
    """Regressão B8: o bug original logava o corpo inteiro (com o token em
    texto puro) em app.email no nível INFO. Mesmo no fallback de dev sem
    SMTP configurado, o token nunca pode aparecer em nenhum log."""
    monkeypatch.setattr("app.core.email.get_settings", lambda: _settings(environment="development"))
    secret_token = "token-super-secreto-nao-pode-vazar"

    with caplog.at_level(logging.DEBUG, logger="app.email"):
        await send_password_reset_email("user@example.com", secret_token)

    assert secret_token not in caplog.text
