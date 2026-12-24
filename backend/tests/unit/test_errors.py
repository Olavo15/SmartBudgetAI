from app.core.errors import (
    InvalidCredentialError,
    InvalidMfaCodeError,
    SessionExpiredError,
    UnauthorizedError,
)


def test_session_expired_is_a_401_unauthorized_subclass_with_a_distinct_code():
    """Regressão A7: SessionExpiredError precisa continuar sendo um 401 (o
    cliente antigo que checa o status HTTP continua funcionando), mas com
    um código próprio que o cliente usa para decidir se desloga ou não."""
    exc = SessionExpiredError("Sessão inválida ou expirada.")
    assert isinstance(exc, UnauthorizedError)
    assert exc.status_code == 401
    assert exc.code == "session_expired"


def test_generic_unauthorized_keeps_its_own_code():
    exc = UnauthorizedError("Credenciais inválidas.")
    assert exc.status_code == 401
    assert exc.code == "unauthorized"


def test_invalid_credential_and_invalid_mfa_code_are_422_not_401():
    """A7: senha/código errados num endpoint JÁ AUTENTICADO não podem ser
    401 — o cliente deslogaria o usuário sem nenhuma mensagem."""
    assert InvalidCredentialError("Senha atual incorreta.").status_code == 422
    assert InvalidCredentialError("x").code == "invalid_credentials"
    assert InvalidMfaCodeError("Código inválido.").status_code == 422
    assert InvalidMfaCodeError("x").code == "invalid_mfa_code"
