class AppError(Exception):
    """Base for domain errors translated into structured API responses."""

    status_code: int = 400
    code: str = "app_error"

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationAppError(AppError):
    status_code = 422
    code = "validation_error"


class UnauthorizedError(AppError):
    """401 genérico — credenciais inválidas no LOGIN, desafio de MFA
    inválido/expirado, token de reset inválido/expirado: nenhum desses tem
    uma sessão (bearer token) para derrubar, já que acontecem ANTES de
    existir uma. Para o caso que efetivamente tem uma sessão em jogo, usar
    `SessionExpiredError` (ver abaixo) — não este."""

    status_code = 401
    code = "unauthorized"


class SessionExpiredError(UnauthorizedError):
    """A7: único código que o cliente (packages/app-core/src/api.rs) trata
    como "derrube a sessão local" — usado exclusivamente por
    `get_current_user` quando o bearer token em si é inválido/expirado/
    revogado. Antes, o cliente deslogava em QUALQUER 401 de QUALQUER
    chamada autenticada — incluindo um código de MFA errado ao tentar
    desativar o MFA, que também usava 401 e esvaziava a sessão sem
    nenhuma mensagem."""

    code = "session_expired"


class InvalidCredentialError(AppError):
    """A7: senha atual incorreta num endpoint JÁ AUTENTICADO (ex.: confirmar
    a senha para desativar o MFA ou excluir a conta) — contexto diferente
    de UnauthorizedError: a SESSÃO (bearer token) continua válida, só a
    credencial adicional informada é que está errada. Usar 401 aqui
    disparava o logout automático do cliente para um erro que deveria só
    mostrar uma mensagem e deixar o usuário tentar de novo."""

    status_code = 422
    code = "invalid_credentials"


class InvalidMfaCodeError(AppError):
    """A7: código TOTP incorreto num endpoint JÁ AUTENTICADO (confirmar
    cadastro de MFA, desativar MFA, excluir conta) — mesma distinção de
    `InvalidCredentialError` em relação a `UnauthorizedError`. A verificação
    de MFA durante o LOGIN (`POST /auth/mfa/verify`, antes de existir uma
    sessão) continua usando `UnauthorizedError`/401 de propósito: não há
    sessão nenhuma ali para derrubar."""

    status_code = 422
    code = "invalid_mfa_code"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "service_unavailable"


class TooManyRequestsError(AppError):
    status_code = 429
    code = "too_many_requests"
