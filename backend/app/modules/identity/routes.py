from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import send_password_reset_email, should_expose_dev_password_reset_token
from app.core.rate_limit import apply_progressive_delay, enforce_rate_limit, reset_rate_limit
from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user, get_identity_service
from app.modules.identity.models import User
from app.modules.identity.schemas import (
    AcceptTermsRequest,
    AccountDeletionRequest,
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    MfaDisableRequest,
    MfaEnrollConfirmRequest,
    MfaEnrollConfirmResponse,
    MfaEnrollStartRequest,
    MfaEnrollStartResponse,
    MfaVerifyRequest,
    PasswordResetConfirmRequest,
    PasswordResetStartRequest,
    PasswordResetStartResponse,
    RegisterRequest,
    SessionResponse,
    UpdateProfileRequest,
    UserResponse,
)
from app.modules.identity.security import hash_token
from app.modules.identity.service import IdentityService

router = APIRouter(prefix="/auth", tags=["identity"])
_bearer_scheme = HTTPBearer()

_LOGIN_MAX_ATTEMPTS = 5
_LOGIN_WINDOW_SECONDS = 300
# Punição adicional só por e-mail (sem IP): o limite por (IP, e-mail) acima
# não impede um ataque distribuído por muitos IPs contra UMA conta-alvo
# específica (cada IP novo ganha seu próprio contador). A10: um BLOQUEIO
# rígido aqui seria uma arma — quem só sabe o e-mail da vítima (não a
# senha) conseguiria impedi-la de entrar mandando algumas tentativas
# erradas a cada janela. Por isso é um atraso crescente (ver
# apply_progressive_delay), não um `enforce_rate_limit`: o dono da conta,
# com a senha certa, sempre consegue entrar, só que cada vez mais devagar
# conforme mais tentativas (de qualquer origem) se acumulam na janela.
_LOGIN_EMAIL_DELAY_WINDOW_SECONDS = 900
_LOGIN_EMAIL_DELAY_BASE_SECONDS = 1.0
_LOGIN_EMAIL_DELAY_MAX_SECONDS = 8.0
_REGISTER_MAX_ATTEMPTS = 10
_REGISTER_WINDOW_SECONDS = 3600
_PASSWORD_RESET_MAX_ATTEMPTS = 5
_PASSWORD_RESET_WINDOW_SECONDS = 3600


@router.post("/register", response_model=UserResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    # Limita por IP (não por e-mail, que muda a cada tentativa) para reduzir
    # o volume de enumeração de contas via respostas distintas de conflito.
    await enforce_rate_limit(
        f"register_attempts:{request.client.host if request.client else 'unknown'}",
        _REGISTER_MAX_ATTEMPTS,
        _REGISTER_WINDOW_SECONDS,
    )
    user = await identity_service.register(payload.email, payload.password, payload.name, payload.terms_version)
    await db.commit()
    return user


@router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    identity_service: IdentityService = Depends(get_identity_service),
) -> LoginResponse:
    rate_limit_key = f"login_attempts:{request.client.host if request.client else 'unknown'}:{payload.email}"
    email_rate_limit_key = f"login_attempts_email:{payload.email}"
    await enforce_rate_limit(rate_limit_key, _LOGIN_MAX_ATTEMPTS, _LOGIN_WINDOW_SECONDS)
    await apply_progressive_delay(
        email_rate_limit_key,
        _LOGIN_EMAIL_DELAY_WINDOW_SECONDS,
        _LOGIN_EMAIL_DELAY_BASE_SECONDS,
        _LOGIN_EMAIL_DELAY_MAX_SECONDS,
    )
    result = await identity_service.login(payload.email, payload.password)
    # Só zera os contadores quando a senha SOZINHA já bastou para logar.
    # Quando `mfa_required` é True, a senha certa ainda não é uma sessão —
    # zerar aqui permitiria que quem já sabe a senha (mas não o segundo
    # fator) reiniciasse o limite de tentativas de login a cada chamada,
    # na prática removendo o rate limit para esse atacante.
    if not result.mfa_required:
        await reset_rate_limit(rate_limit_key)
        await reset_rate_limit(email_rate_limit_key)
    await db.commit()
    return LoginResponse(
        mfa_required=result.mfa_required,
        access_token=result.access_token,
        challenge_token=result.challenge_token,
        user=UserResponse.model_validate(result.user),
    )


@router.post("/password-reset/start", response_model=PasswordResetStartResponse)
async def start_password_reset(
    payload: PasswordResetStartRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db_session),
    identity_service: IdentityService = Depends(get_identity_service),
) -> PasswordResetStartResponse:
    await enforce_rate_limit(
        f"password_reset_attempts:{request.client.host if request.client else 'unknown'}",
        _PASSWORD_RESET_MAX_ATTEMPTS,
        _PASSWORD_RESET_WINDOW_SECONDS,
    )
    token = await identity_service.start_password_reset(payload.email)
    await db.commit()
    # B8: agendado como BackgroundTasks (roda DEPOIS da resposta HTTP ser
    # enviada) para o round-trip do provedor SMTP nunca travar a resposta
    # de "/password-reset/start" — e só depois do commit acima, pra nunca
    # mandar e-mail de um token que por algum motivo não foi persistido.
    if token is not None:
        background_tasks.add_task(send_password_reset_email, payload.email, token)
    expose_token = token if (token and should_expose_dev_password_reset_token()) else None
    return PasswordResetStartResponse(dev_token=expose_token)


@router.post("/password-reset/confirm", response_model=UserResponse)
async def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    db: AsyncSession = Depends(get_db_session),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    user = await identity_service.confirm_password_reset(payload.token, payload.new_password)
    await db.commit()
    return user


@router.post("/mfa/verify", response_model=SessionResponse)
async def verify_mfa(
    payload: MfaVerifyRequest,
    db: AsyncSession = Depends(get_db_session),
    identity_service: IdentityService = Depends(get_identity_service),
) -> SessionResponse:
    user, token = await identity_service.verify_mfa_challenge(payload.challenge_token, payload.code)
    await db.commit()
    return SessionResponse(access_token=token, user=UserResponse.model_validate(user))


@router.post("/logout", status_code=204)
async def logout(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
    identity_service: IdentityService = Depends(get_identity_service),
) -> None:
    await identity_service.revoke_session(credentials.credentials)
    await db.commit()


@router.post("/logout-all-devices", status_code=204)
async def logout_all_devices(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> None:
    """A8: "Sair de todos os dispositivos" — revoga toda sessão ativa do
    usuário, não só a desta chamada (ver IdentityService.revoke_all_sessions)."""
    await identity_service.revoke_all_sessions(current_user)
    await db.commit()


@router.get("/me", response_model=UserResponse)
async def me(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_profile(
    payload: UpdateProfileRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    user = await identity_service.update_profile(current_user, payload.name)
    await db.commit()
    return user


@router.post("/me/accept-terms", response_model=UserResponse)
async def accept_terms(
    payload: AcceptTermsRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    user = await identity_service.accept_terms(current_user, payload.terms_version)
    await db.commit()
    return user


@router.post("/change-password", response_model=UserResponse)
async def change_password(
    payload: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    user = await identity_service.change_password(current_user, payload.current_password, payload.new_password)
    await db.commit()
    return user


@router.get("/me/export")
async def export_account(
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> dict:
    return await identity_service.export_account_data(current_user)


@router.delete("/me", status_code=204)
async def delete_account(
    payload: AccountDeletionRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> None:
    await identity_service.delete_account(current_user, payload.password, payload.code)
    await db.commit()


@router.post("/mfa/enroll/start", response_model=MfaEnrollStartResponse)
async def start_mfa_enrollment(
    payload: MfaEnrollStartRequest,
    db: AsyncSession = Depends(get_db_session),
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> MfaEnrollStartResponse:
    enrollment = await identity_service.start_mfa_enrollment(
        current_user, payload.password, hash_token(credentials.credentials)
    )
    await db.commit()
    return MfaEnrollStartResponse(
        secret=enrollment.secret,
        provisioning_uri=enrollment.provisioning_uri,
        qr_code_data_uri=enrollment.qr_code_data_uri,
    )


@router.post("/mfa/enroll/confirm", response_model=MfaEnrollConfirmResponse)
async def confirm_mfa_enrollment(
    payload: MfaEnrollConfirmRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> MfaEnrollConfirmResponse:
    recovery_codes = await identity_service.confirm_mfa_enrollment(current_user, payload.code)
    await db.commit()
    return MfaEnrollConfirmResponse(
        user=UserResponse.model_validate(current_user), recovery_codes=recovery_codes
    )


@router.post("/mfa/disable", response_model=UserResponse)
async def disable_mfa(
    payload: MfaDisableRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    await identity_service.disable_mfa(current_user, payload.code, payload.password)
    await db.commit()
    return current_user


@router.post("/tutorial-complete", response_model=UserResponse)
async def complete_tutorial(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    await identity_service.mark_tutorial_seen(current_user)
    await db.commit()
    return current_user
