"""Testes de MFA com TOTP real via `pyotp` — nenhum código é mockado, os
testes geram o mesmo código que um app autenticador geraria a partir do
secret devolvido pelo enroll."""

import time

import pyotp
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    ConflictError,
    InvalidCredentialError,
    InvalidMfaCodeError,
    TooManyRequestsError,
    UnauthorizedError,
    ValidationAppError,
)
from app.modules.identity.service import IdentityService


_PASSWORD = "s3nha-forte"
_SESSION_HASH = "sessao-de-teste-hash"


async def _register_and_enroll(service: IdentityService, email: str) -> tuple:
    user = await service.register(email, _PASSWORD, "Teste")
    enrollment = await service.start_mfa_enrollment(user, _PASSWORD, _SESSION_HASH)
    return user, enrollment


def _next_step_code(totp: "pyotp.TOTP") -> str:
    """Código do próximo time-step (30s à frente) — simula o app autenticador
    tendo avançado para o próximo código, já que a proteção contra replay
    (ver IdentityService._consume_totp_code) rejeita reaproveitar o mesmo
    código dentro da mesma janela de validade entre duas ações distintas
    (ex.: confirmar o enroll e, na sequência, fazer login)."""
    return totp.at(time.time() + 30)


def _step_code(totp: "pyotp.TOTP", steps_ahead: int) -> str:
    """Código `steps_ahead` time-steps (de 30s) à frente de agora — a
    proteção contra replay é por time-step (ver _consume_totp_code), não
    por secret, então uma sequência de 3+ ações no mesmo teste precisa de
    um time-step distinto para cada uma."""
    return totp.at(time.time() + steps_ahead * 30)


@pytest.mark.asyncio
async def test_enrollment_is_pending_until_confirmed(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-pendente@example.com")

    assert user.mfa_enabled is False
    assert enrollment.provisioning_uri.startswith("otpauth://totp/")
    assert enrollment.qr_code_data_uri.startswith("data:image/png;base64,")

    # Login continua de etapa única enquanto não houver confirmação.
    result = await service.login("mfa-pendente@example.com", "s3nha-forte")
    assert result.mfa_required is False
    assert result.access_token is not None


@pytest.mark.asyncio
async def test_start_enrollment_is_idempotent_while_pending_same_session(db_session: AsyncSession):
    """Regressão: reabrir a tela de Segurança antes de confirmar, NA MESMA
    sessão, não pode gerar um secret novo e invalidar o QR code que o
    usuário já escaneou."""
    service = IdentityService(db_session)
    user, first_enrollment = await _register_and_enroll(service, "mfa-reabrir@example.com")

    second_enrollment = await service.start_mfa_enrollment(user, _PASSWORD, _SESSION_HASH)
    assert second_enrollment.secret == first_enrollment.secret

    # O código gerado a partir do secret da primeira chamada continua válido.
    code = pyotp.TOTP(first_enrollment.secret).now()
    await service.confirm_mfa_enrollment(user, code)
    assert user.mfa_enabled is True

    # Depois de confirmado (MFA já ativo), start_mfa_enrollment deve
    # recusar — ver test_start_enrollment_rejected_when_mfa_already_enabled.
    with pytest.raises(ConflictError):
        await service.start_mfa_enrollment(user, _PASSWORD, _SESSION_HASH)


@pytest.mark.asyncio
async def test_start_enrollment_rejects_wrong_password(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("mfa-senha-errada@example.com", _PASSWORD, "Teste")

    with pytest.raises(InvalidCredentialError):
        await service.start_mfa_enrollment(user, "senha-errada-qualquer", _SESSION_HASH)


@pytest.mark.asyncio
async def test_start_enrollment_generates_new_secret_for_a_different_session(db_session: AsyncSession):
    """Regressão de segurança principal: o secret pendente só pode ser
    reaproveitado pela MESMA sessão que o criou — sem isso, uma sessão
    roubada por alguns minutos conseguia "plantar" um secret que a vítima,
    numa sessão diferente (ex.: depois de relogar), acabaria vendo/usando
    sem saber que o invasor também o conhece."""
    service = IdentityService(db_session)
    user, first_enrollment = await _register_and_enroll(service, "mfa-outra-sessao@example.com")

    other_session_enrollment = await service.start_mfa_enrollment(user, _PASSWORD, "outra-sessao-hash-diferente")
    assert other_session_enrollment.secret != first_enrollment.secret


@pytest.mark.asyncio
async def test_start_enrollment_rejected_when_mfa_already_enabled(db_session: AsyncSession):
    """Regressão de segurança: com MFA já ativo, chamar start_mfa_enrollment
    de novo não pode gerar um secret novo e sobrescrever o antigo — quem só
    tiver o token de sessão (sem senha nem o autenticador da vítima)
    poderia calcular um código a partir do secret recém-gerado (devolvido
    na própria resposta) e usá-lo para desativar o MFA da vítima."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-ja-ativo@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())
    assert user.mfa_enabled is True

    with pytest.raises(ConflictError):
        await service.start_mfa_enrollment(user, _PASSWORD, _SESSION_HASH)

    # O secret original continua válido — não foi sobrescrito.
    assert user.mfa_secret_encrypted is not None


@pytest.mark.asyncio
async def test_confirm_enrollment_with_real_totp_code_enables_mfa(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-confirma@example.com")

    code = pyotp.TOTP(enrollment.secret).now()
    await service.confirm_mfa_enrollment(user, code)

    assert user.mfa_enabled is True


@pytest.mark.asyncio
async def test_confirm_enrollment_rejects_wrong_code(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, _enrollment = await _register_and_enroll(service, "mfa-codigo-errado@example.com")

    with pytest.raises(InvalidMfaCodeError):
        await service.confirm_mfa_enrollment(user, "000000")
    assert user.mfa_enabled is False


@pytest.mark.asyncio
async def test_confirm_enrollment_without_pending_secret_is_rejected(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("mfa-sem-pendencia@example.com", "s3nha-forte", "Teste")

    with pytest.raises(ValidationAppError):
        await service.confirm_mfa_enrollment(user, "123456")


@pytest.mark.asyncio
async def test_login_requires_two_steps_once_mfa_enabled(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-duas-etapas@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    result = await service.login("mfa-duas-etapas@example.com", "s3nha-forte")
    assert result.mfa_required is True
    assert result.access_token is None
    assert result.challenge_token is not None

    verified_user, token = await service.verify_mfa_challenge(result.challenge_token, _next_step_code(totp))
    assert verified_user.id == user.id
    assert token

    current = await service.get_current_user(token)
    assert current.id == user.id


@pytest.mark.asyncio
async def test_mfa_challenge_rejects_wrong_code(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-desafio-errado@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    result = await service.login("mfa-desafio-errado@example.com", "s3nha-forte")

    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(result.challenge_token, "000000")


@pytest.mark.asyncio
async def test_mfa_challenge_cannot_be_reused(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-ticket-unico@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    result = await service.login("mfa-ticket-unico@example.com", "s3nha-forte")
    code = _next_step_code(totp)
    await service.verify_mfa_challenge(result.challenge_token, code)

    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(result.challenge_token, code)


@pytest.mark.asyncio
async def test_unknown_challenge_token_is_rejected(db_session: AsyncSession):
    service = IdentityService(db_session)

    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge("token-que-nunca-existiu", "123456")


@pytest.mark.asyncio
async def test_disable_mfa_requires_valid_code_and_reverts_to_single_step_login(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-desativa@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    with pytest.raises(InvalidMfaCodeError):
        await service.disable_mfa(user, "000000", _PASSWORD)
    assert user.mfa_enabled is True

    await service.disable_mfa(user, _next_step_code(totp), _PASSWORD)
    assert user.mfa_enabled is False
    assert user.mfa_secret_encrypted is None

    result = await service.login("mfa-desativa@example.com", "s3nha-forte")
    assert result.mfa_required is False
    assert result.access_token is not None


@pytest.mark.asyncio
async def test_disable_mfa_rejects_wrong_password(db_session: AsyncSession):
    """Regressão de segurança: desativar o MFA exige a senha atual — uma
    sessão roubada (sem a senha) não pode desligar a proteção mesmo que
    consiga calcular um código TOTP válido."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-desativa-senha@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    with pytest.raises(InvalidCredentialError):
        await service.disable_mfa(user, _next_step_code(totp), "senha-errada-qualquer")
    assert user.mfa_enabled is True


@pytest.mark.asyncio
async def test_disable_mfa_rejected_when_not_enabled(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("mfa-nunca-ativado@example.com", "s3nha-forte", "Teste")

    with pytest.raises(ValidationAppError):
        await service.disable_mfa(user, "123456", "s3nha-forte")


@pytest.mark.asyncio
async def test_totp_code_cannot_be_reused_across_different_actions(db_session: AsyncSession):
    """Regressão da proteção contra replay (ver
    IdentityService._consume_totp_code): o mesmo código TOTP, mesmo válido
    pela janela de tempo, não pode autenticar duas ações distintas."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-replay@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    code = totp.now()

    await service.confirm_mfa_enrollment(user, code)
    assert user.mfa_enabled is True

    result = await service.login("mfa-replay@example.com", "s3nha-forte")
    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(result.challenge_token, code)


@pytest.mark.asyncio
async def test_secret_is_encrypted_at_rest(db_session: AsyncSession):
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-criptografia@example.com")

    assert user.mfa_secret_encrypted is not None
    assert user.mfa_secret_encrypted != enrollment.secret
    assert enrollment.secret not in user.mfa_secret_encrypted


@pytest.mark.asyncio
async def test_password_reset_clears_pending_mfa_secret(db_session: AsyncSession):
    """Regressão B6 (ponto 2): redefinir a senha precisa apagar um secret
    de MFA PENDENTE (ainda não confirmado) — se o motivo do reset foi uma
    sessão comprometida, essa sessão pode ter "plantado" o secret pendente."""
    service = IdentityService(db_session)
    user, _enrollment = await _register_and_enroll(service, "mfa-reset-limpa@example.com")
    assert user.mfa_secret_encrypted is not None
    assert user.mfa_enabled is False

    reset_token = await service.start_password_reset("mfa-reset-limpa@example.com")
    await service.confirm_password_reset(reset_token, "N0va#Senha123")

    assert user.mfa_secret_encrypted is None
    assert user.mfa_secret_pending_at is None
    assert user.mfa_secret_pending_session_hash is None


@pytest.mark.asyncio
async def test_mfa_challenge_is_invalidated_after_five_wrong_codes(db_session: AsyncSession):
    """Regressão B7: sem limite, um desafio válido por 5 minutos aceitava
    tentativas TOTP ilimitadas (força bruta viável com poucos códigos
    válidos por vez). Agora o 5º código errado já invalida o desafio —
    nem o código CERTO funciona depois disso."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-forca-bruta@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    result = await service.login("mfa-forca-bruta@example.com", "s3nha-forte")

    for _ in range(5):
        with pytest.raises(UnauthorizedError):
            await service.verify_mfa_challenge(result.challenge_token, "000000")

    # O desafio já está invalidado — mesmo o código certo não funciona mais.
    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(result.challenge_token, _next_step_code(totp))


@pytest.mark.asyncio
async def test_mfa_verification_is_rate_limited_per_user_across_challenges(db_session: AsyncSession):
    """Regressão B7: gerar um novo desafio de login a cada 5 tentativas
    erradas (cada desafio tem seu próprio limite de 5) não pode burlar o
    rate limit — o limite de 10 tentativas / 15 min é por USUÁRIO, não por
    desafio."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-rate-limit@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())

    # Até 3 desafios novos (login de novo a cada um) x 5 tentativas erradas
    # cada = 15 tentativas no total, bem mais que o limite de 10 por
    # usuário — se o rate limit fosse por desafio (e não por usuário),
    # nenhuma dessas rodadas seria bloqueada, já que cada desafio novo tem
    # seu próprio limite de 5 (ver test_mfa_challenge_is_invalidated_...).
    rate_limited = False
    for _ in range(3):
        login_result = await service.login("mfa-rate-limit@example.com", "s3nha-forte")
        for _ in range(5):
            try:
                await service.verify_mfa_challenge(login_result.challenge_token, "000000")
            except TooManyRequestsError:
                rate_limited = True
                break
            except UnauthorizedError:
                continue
        if rate_limited:
            break

    assert rate_limited, "esperava bloqueio por rate limit antes de esgotar 3 desafios novos"


@pytest.mark.asyncio
async def test_confirm_enrollment_returns_ten_usable_recovery_codes(db_session: AsyncSession):
    """A9: sem recovery codes, perder o autenticador (celular roubado,
    trocado, formatado) significava perder a conta para sempre, já que
    redefinir a senha não desativa o MFA de propósito."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-recovery-gera@example.com")

    codes = await service.confirm_mfa_enrollment(user, pyotp.TOTP(enrollment.secret).now())

    assert len(codes) == 10
    assert len(set(codes)) == 10
    for code in codes:
        assert len(code) == 9 and code[4] == "-"


@pytest.mark.asyncio
async def test_login_with_recovery_code_works_without_authenticator(db_session: AsyncSession):
    """Fluxo principal do A9: perdeu o autenticador, mas ainda tem os
    códigos de recuperação anotados — consegue completar o login mesmo sem
    conseguir gerar nenhum código TOTP válido."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-recovery-login@example.com")
    codes = await service.confirm_mfa_enrollment(user, pyotp.TOTP(enrollment.secret).now())

    result = await service.login("mfa-recovery-login@example.com", _PASSWORD)
    assert result.mfa_required is True

    verified_user, token = await service.verify_mfa_challenge(result.challenge_token, codes[0])
    assert verified_user.id == user.id
    assert token

    current = await service.get_current_user(token)
    assert current.id == user.id


@pytest.mark.asyncio
async def test_recovery_code_is_single_use(db_session: AsyncSession):
    """Regressão de segurança: um código de recuperação vazado (ex.:
    guardado num lugar inseguro) só pode ser explorado uma vez — depois de
    consumido, nem o dono consegue reusá-lo."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-recovery-uma-vez@example.com")
    codes = await service.confirm_mfa_enrollment(user, pyotp.TOTP(enrollment.secret).now())

    first_challenge = await service.login("mfa-recovery-uma-vez@example.com", _PASSWORD)
    await service.verify_mfa_challenge(first_challenge.challenge_token, codes[0])

    second_challenge = await service.login("mfa-recovery-uma-vez@example.com", _PASSWORD)
    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(second_challenge.challenge_token, codes[0])


@pytest.mark.asyncio
async def test_recovery_code_is_accepted_case_insensitively_and_trimmed(db_session: AsyncSession):
    """Os códigos são exibidos em maiúsculas (ver generate_recovery_codes),
    mas digitar em minúsculas ou com espaço ao redor (comum ao colar de um
    gerenciador de senhas/anotação) não pode falhar por um detalhe de
    formatação que o usuário não controla."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-recovery-case@example.com")
    codes = await service.confirm_mfa_enrollment(user, pyotp.TOTP(enrollment.secret).now())

    result = await service.login("mfa-recovery-case@example.com", _PASSWORD)
    verified_user, token = await service.verify_mfa_challenge(
        result.challenge_token, f"  {codes[0].lower()}  "
    )
    assert verified_user.id == user.id
    assert token


@pytest.mark.asyncio
async def test_disable_mfa_clears_recovery_codes(db_session: AsyncSession):
    """A9: sem MFA ativo, códigos de recuperação não têm mais propósito e
    não podem sobreviver para uma reativação futura — senão, reativar o MFA
    mais tarde reabriria uma porta dos fundos com códigos que o usuário
    talvez nem lembre mais de ter anotado."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-recovery-desativa@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    codes = await service.confirm_mfa_enrollment(user, totp.now())

    await service.disable_mfa(user, _next_step_code(totp), _PASSWORD)
    assert await service._mfa_recovery_codes.count_remaining(user.id) == 0

    second_enrollment = await service.start_mfa_enrollment(user, _PASSWORD, _SESSION_HASH)
    await service.confirm_mfa_enrollment(
        user, _step_code(pyotp.TOTP(second_enrollment.secret), -1)
    )

    result = await service.login("mfa-recovery-desativa@example.com", _PASSWORD)
    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(result.challenge_token, codes[0])


@pytest.mark.asyncio
async def test_reenrollment_invalidates_previous_recovery_codes(db_session: AsyncSession):
    """Regressão de segurança: reativar o MFA (desativar e cadastrar outro
    dispositivo) gera um secret TOTP novo — os códigos de recuperação da
    ativação anterior não podem continuar valendo para o secret novo."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-recovery-reativa@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    old_codes = await service.confirm_mfa_enrollment(user, totp.now())

    await service.disable_mfa(user, _next_step_code(totp), _PASSWORD)
    second_enrollment = await service.start_mfa_enrollment(user, _PASSWORD, _SESSION_HASH)
    new_codes = await service.confirm_mfa_enrollment(
        user, _step_code(pyotp.TOTP(second_enrollment.secret), -1)
    )

    assert set(old_codes).isdisjoint(set(new_codes))

    result = await service.login("mfa-recovery-reativa@example.com", _PASSWORD)
    with pytest.raises(UnauthorizedError):
        await service.verify_mfa_challenge(result.challenge_token, old_codes[0])


@pytest.mark.asyncio
async def test_password_reset_does_not_clear_confirmed_mfa(db_session: AsyncSession):
    """Reset de senha nunca removeu o segundo fator de propósito quando o
    MFA já está confirmado/ativo — só o secret PENDENTE (não confirmado) é
    limpo."""
    service = IdentityService(db_session)
    user, enrollment = await _register_and_enroll(service, "mfa-reset-mantem@example.com")
    totp = pyotp.TOTP(enrollment.secret)
    await service.confirm_mfa_enrollment(user, totp.now())
    assert user.mfa_enabled is True

    reset_token = await service.start_password_reset("mfa-reset-mantem@example.com")
    await service.confirm_password_reset(reset_token, "N0va#Senha123")

    assert user.mfa_enabled is True
    assert user.mfa_secret_encrypted is not None
