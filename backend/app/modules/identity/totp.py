"""TOTP (RFC 6238) real via `pyotp` — nada de mock ou validação aproximada."""

import base64
import time
from io import BytesIO

import pyotp
import qrcode

_ISSUER = "SmartBudget AI"
_STEP_SECONDS = 30


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def build_provisioning_uri(secret: str, email: str) -> str:
    return pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name=_ISSUER)


def verify_totp_code(secret: str, code: str) -> bool:
    return pyotp.totp.TOTP(secret).verify(code, valid_window=1)


def matching_time_step(secret: str, code: str) -> int | None:
    """Devolve o time-step (janela de 30s) que validou `code`, testando o
    step atual e os vizinhos (mesma janela de `verify_totp_code`, que usa
    `valid_window=1`) — ou None se o código não bate com nenhum deles.
    Usado para registrar o step exato como consumido e impedir reuso do
    mesmo código dentro da janela."""
    totp = pyotp.totp.TOTP(secret)
    current_step = int(time.time() // _STEP_SECONDS)
    for step in (current_step - 1, current_step, current_step + 1):
        if totp.at(step * _STEP_SECONDS) == code:
            return step
    return None


def build_qr_code_data_uri(provisioning_uri: str) -> str:
    image = qrcode.make(provisioning_uri)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{encoded}"
