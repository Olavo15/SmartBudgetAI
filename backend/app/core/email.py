"""Envio de e-mail transacional via SMTP — o único protocolo que praticamente
todo provedor transacional (SES, Postmark, SendGrid, Mailgun etc.) expõe em
comum, sem amarrar este código a um SDK/API específico de um fornecedor.

Antes desta correção (B8), `_deliver` só chamava `logger.info` com o corpo
completo (incluindo o token de reset em texto puro) e nenhum e-mail de
verdade saía: "recuperar senha" era, na prática, perder a conta. Agora:
- o envio de verdade acontece aqui (bloqueante, por isso rodado em thread via
  `asyncio.to_thread` — ver `send_password_reset_email`); quem dispara o
  envio (ver `routes.py`) o agenda como `BackgroundTasks`, então a resposta
  HTTP não espera o round-trip do SMTP;
- o corpo do e-mail NUNCA é logado, em nenhum ambiente — só end-ereço e
  assunto, mesmo que o nível INFO esteja ligado;
- fora de `environment=development`, a aplicação recusa subir sem um
  `smtp_host` configurado (ver `validate_email_provider_configured`, chamado
  no lifespan de `app/main.py`) — sem isto, um deploy de produção sem SMTP
  configurado subia normalmente e silenciosamente não entregava nada."""

import asyncio
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

logger = logging.getLogger("app.email")


class EmailProviderNotConfiguredError(RuntimeError):
    pass


def validate_email_provider_configured() -> None:
    """Chamado no startup (ver app/main.py): fora de desenvolvimento, a
    aplicação precisa recusar subir sem um provedor de e-mail de verdade
    configurado — silenciosamente não entregar nada (o bug original) é pior
    do que não subir."""
    settings = get_settings()
    if settings.environment == "development":
        return
    if not settings.smtp_host or not settings.smtp_from_address:
        raise EmailProviderNotConfiguredError(
            "SMTP_HOST e SMTP_FROM_ADDRESS precisam estar configurados fora de "
            "environment=development — sem isso, e-mails transacionais (ex.: "
            "redefinição de senha) não seriam entregues a ninguém."
        )


def _send_sync(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    if not settings.smtp_host or not settings.smtp_from_address:
        # Dev sem SMTP configurado: loga só os metadados (nunca o corpo) e
        # segue — o fluxo de teste local usa `should_expose_dev_password_reset_token`
        # para o próprio chamador decidir se expõe o token de outra forma.
        logger.info("SMTP não configurado — e-mail para %s (%s) não foi enviado.", to, subject)
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from_address
    message["To"] = to
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
        if settings.smtp_use_tls:
            client.starttls()
        if settings.smtp_username and settings.smtp_password:
            client.login(settings.smtp_username, settings.smtp_password)
        client.send_message(message)


async def _deliver(to: str, subject: str, body: str) -> None:
    try:
        await asyncio.to_thread(_send_sync, to, subject, body)
    except Exception:
        logger.exception("Falha ao enviar e-mail para %s (%s).", to, subject)


async def send_password_reset_email(to: str, token: str) -> None:
    body = (
        "Recebemos um pedido para redefinir sua senha no SmartBudget AI.\n"
        f"Use este código para definir uma nova senha: {token}\n"
        "Se você não pediu isso, ignore este e-mail."
    )
    await _deliver(to, "Redefinição de senha — SmartBudget AI", body)


def should_expose_dev_password_reset_token() -> bool:
    """True só quando `EXPOSE_DEV_PASSWORD_RESET_TOKEN=true` for setado
    explicitamente (ver app/core/config.py) — nunca por dedução a partir de
    `environment`, para não depender de ninguém lembrar de setar
    `ENVIRONMENT=production` corretamente no deploy real."""
    return get_settings().expose_dev_password_reset_token
