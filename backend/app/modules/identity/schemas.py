import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_PASSWORD_MIN_LENGTH = 8

# BL-07: versão vigente dos Termos de Uso/Política de Privacidade (ver
# packages/app-ui/src/pages/legal.rs, que precisa manter o MESMO valor).
# Incrementar sempre que o texto mudar de forma relevante — quem aceitou
# uma versão antiga precisa ver e aceitar a nova antes de continuar
# usando o app (ver IdentityService.accept_terms).
CURRENT_TERMS_VERSION = "2"


def _validate_password_strength(password: str) -> str:
    """Espelha no backend as mesmas regras já mostradas como feedback visual
    no formulário de cadastro (packages/app-ui/src/pages/register.rs) — sem
    isso, a barra de força na UI era só decorativa: a API aceitava qualquer
    string, inclusive vazia.

    A6: todas as classes de caractere usam só o intervalo ASCII (`[0-9]`,
    não `\\d`; `[^a-zA-Z0-9]`, não `[^\\w\\s]`) para bater exatamente com o
    que o frontend calcula (`char::is_ascii_digit`/`is_ascii_alphanumeric`
    em register.rs). Sem isso, `\\d` e `\\w` do Python (que por padrão
    reconhecem dígitos/letras Unicode, não só ASCII) discordavam da UI: uma
    senha como "Segredo1ç" passava como válida na tela (a UI conta "ç" como
    caractere especial) e era recusada aqui (o Python não conta "ç" como
    "não-\\w", já que "ç" É uma letra Unicode válida para \\w)."""
    if len(password) < _PASSWORD_MIN_LENGTH:
        raise ValueError(f"A senha deve ter pelo menos {_PASSWORD_MIN_LENGTH} caracteres.")
    if not re.search(r"[A-Z]", password):
        raise ValueError("A senha deve ter ao menos uma letra maiúscula.")
    if not re.search(r"[0-9]", password):
        raise ValueError("A senha deve ter ao menos um dígito.")
    if not re.search(r"[^a-zA-Z0-9]", password):
        raise ValueError("A senha deve ter ao menos um caractere especial.")
    return password


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    name: str
    # B13: registra QUAL versão dos Termos de Uso/Política de Privacidade
    # (ver packages/app-ui/src/pages/legal.rs) o usuário aceitou e QUANDO —
    # antes, o checkbox de aceite era só uma trava de UI, nunca chegava a
    # ser enviado ao backend (nenhum registro de consentimento existia).
    terms_version: str = Field(min_length=1)

    @field_validator("password")
    @classmethod
    def _password_strength(cls, value: str) -> str:
        return _validate_password_strength(value)

    @field_validator("terms_version")
    @classmethod
    def _must_be_current_version(cls, value: str) -> str:
        # BL-07: o servidor aceitava qualquer texto como "aceite" — um
        # cliente desatualizado (ou uma chamada manual) podia gravar
        # `terms_version="qualquer coisa"` como se fosse um consentimento
        # válido. Só a versão vigente conta como aceite de verdade.
        if value != CURRENT_TERMS_VERSION:
            raise ValueError(
                f"Versão dos Termos desatualizada (recebida: {value!r}, vigente: "
                f"{CURRENT_TERMS_VERSION!r}). Atualize o aplicativo e aceite os Termos de novo."
            )
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UpdateProfileRequest(BaseModel):
    """U14: antes não havia jeito de trocar o nome estando logado — só no
    cadastro."""

    name: str = Field(min_length=1, max_length=120)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _password_strength(cls, value: str) -> str:
        return _validate_password_strength(value)


class AcceptTermsRequest(BaseModel):
    """BL-07: quem aceitou uma versão antiga dos Termos (ver
    IdentityService.accept_terms) precisa aceitar a vigente antes de
    continuar — o mesmo texto de ValueError de RegisterRequest."""

    terms_version: str = Field(min_length=1)

    @field_validator("terms_version")
    @classmethod
    def _must_be_current_version(cls, value: str) -> str:
        if value != CURRENT_TERMS_VERSION:
            raise ValueError(
                f"Versão dos Termos desatualizada (recebida: {value!r}, vigente: "
                f"{CURRENT_TERMS_VERSION!r}). Atualize o aplicativo e aceite os Termos de novo."
            )
        return value


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    name: str | None
    is_active: bool
    mfa_enabled: bool
    has_seen_tutorial: bool
    terms_version: str | None
    terms_accepted_at: datetime | None


class SessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class LoginResponse(BaseModel):
    """Resultado da etapa 1 do login. Quando `mfa_required` é True, não há
    `access_token` ainda — o cliente deve chamar POST /auth/mfa/verify com
    `challenge_token` e o código TOTP."""

    mfa_required: bool
    access_token: str | None = None
    challenge_token: str | None = None
    user: UserResponse


class MfaVerifyRequest(BaseModel):
    challenge_token: str
    code: str


class MfaEnrollStartRequest(BaseModel):
    password: str


class MfaEnrollStartResponse(BaseModel):
    secret: str
    provisioning_uri: str
    qr_code_data_uri: str


class MfaEnrollConfirmRequest(BaseModel):
    code: str


class MfaEnrollConfirmResponse(BaseModel):
    user: UserResponse
    # A9: só vem preenchido nesta resposta — é a ÚNICA vez que os códigos
    # de recuperação existem fora de hash (ver MfaRecoveryCode).
    recovery_codes: list[str]


class MfaDisableRequest(BaseModel):
    code: str
    password: str


class PasswordResetStartRequest(BaseModel):
    email: EmailStr


class PasswordResetStartResponse(BaseModel):
    message: str = "Se o e-mail existir, enviamos instruções de redefinição."
    # Só preenchido quando ENVIRONMENT != "production" (ver app/core/email.py)
    # — não existe servidor de e-mail real neste projeto; em dev, isso evita
    # exigir um cliente de e-mail só para testar o fluxo de ponta a ponta.
    dev_token: str | None = None


class PasswordResetConfirmRequest(BaseModel):
    token: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _password_strength(cls, value: str) -> str:
        return _validate_password_strength(value)


class AccountDeletionRequest(BaseModel):
    password: str
    # Só obrigatório quando o usuário tem MFA ativado — ver
    # IdentityService.delete_account.
    code: str | None = None
