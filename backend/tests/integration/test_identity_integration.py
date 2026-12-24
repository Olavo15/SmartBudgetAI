import asyncio
import datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, InvalidCredentialError, SessionExpiredError, UnauthorizedError
from app.database.base import utcnow
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.models import MfaChallenge, PasswordResetToken, UserSession
from app.modules.identity.repository import MfaChallengeRepository, PasswordResetRepository, SessionRepository
from app.modules.identity.service import IdentityService
from app.modules.transactions.domain import CategoryKind
from app.modules.transactions.service import TransactionService


@pytest.mark.asyncio
async def test_register_and_authenticate(db_session: AsyncSession):
    service = IdentityService(db_session)

    user = await service.register("ana@example.com", "s3nha-forte", "Teste")
    assert user.email == "ana@example.com"

    authenticated = await service.authenticate("ana@example.com", "s3nha-forte")
    assert authenticated.id == user.id


@pytest.mark.asyncio
async def test_update_profile_changes_name(db_session: AsyncSession):
    """U14: antes não havia jeito de trocar o nome estando logado."""
    service = IdentityService(db_session)
    user = await service.register("profile-a@example.com", "s3nha-forte", "Nome Antigo")

    updated = await service.update_profile(user, "Nome Novo")

    assert updated.name == "Nome Novo"


@pytest.mark.asyncio
async def test_change_password_requires_current_password(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("profile-b@example.com", "s3nha-forte", "Teste")

    with pytest.raises(InvalidCredentialError):
        await service.change_password(user, "senha-errada", "Senha-Nova-123!")


@pytest.mark.asyncio
async def test_change_password_updates_hash_and_revokes_sessions(db_session: AsyncSession):
    """U14: trocar a senha estando logado (antes só existia via "esqueci
    minha senha") revoga as sessões, como a troca via reset já fazia."""
    service = IdentityService(db_session)
    user = await service.register("profile-c@example.com", "s3nha-forte", "Teste")
    token = await service.issue_session(user)

    await service.change_password(user, "s3nha-forte", "Senha-Nova-123!")

    authenticated = await service.authenticate("profile-c@example.com", "Senha-Nova-123!")
    assert authenticated.id == user.id
    with pytest.raises(SessionExpiredError):
        await service.get_current_user(token)


@pytest.mark.asyncio
async def test_register_bootstraps_default_accounts_and_categories(db_session: AsyncSession):
    """Regressão B10: uma conta recém-criada não pode exigir que o usuário
    saiba montar as contas contábeis (ativo + despesa/receita) antes de
    conseguir registrar o primeiro gasto."""
    service = IdentityService(db_session)
    user = await service.register("ana-bootstrap@example.com", "s3nha-forte", "Teste")

    ledger = LedgerService(db_session)
    accounts = await ledger.list_accounts(user.id)
    accounts_by_name = {a.name: a for a in accounts}

    assert accounts_by_name["Carteira"].type == AccountType.ASSET
    assert accounts_by_name["Despesas"].type == AccountType.EXPENSE
    assert accounts_by_name["Receitas"].type == AccountType.INCOME
    assert accounts_by_name["Contas a pagar"].type == AccountType.LIABILITY

    transactions = TransactionService(db_session)
    categories = await transactions.list_categories(user.id)
    assert len(categories) == 10
    assert any(c.kind == CategoryKind.INCOME for c in categories)
    assert sum(1 for c in categories if c.kind == CategoryKind.EXPENSE) == 9


@pytest.mark.asyncio
async def test_first_expense_requires_no_manual_account_setup(db_session: AsyncSession):
    """Fim a fim do cenário do relatório: logo após o cadastro, sem criar
    NENHUMA conta manualmente, já dá para registrar um gasto usando as
    contas padrão do bootstrap."""
    service = IdentityService(db_session)
    user = await service.register("bruno-primeiro-gasto@example.com", "s3nha-forte", "Teste")

    ledger = LedgerService(db_session)
    accounts = {a.name: a for a in await ledger.list_accounts(user.id)}

    transactions = TransactionService(db_session)
    await transactions.record_expense(
        user.id,
        "Mercado",
        datetime.date.today(),
        Decimal("45.00"),
        from_account_id=accounts["Carteira"].id,
        expense_account_id=accounts["Despesas"].id,
    )

    assert await ledger.get_balance(user.id, accounts["Carteira"].id) == Decimal("-45.00")


@pytest.mark.asyncio
async def test_authenticate_rejects_wrong_password(db_session: AsyncSession):
    service = IdentityService(db_session)
    await service.register("bruno@example.com", "s3nha-forte", "Teste")

    with pytest.raises(UnauthorizedError):
        await service.authenticate("bruno@example.com", "senha-errada")


@pytest.mark.asyncio
async def test_register_rejects_duplicate_email(db_session: AsyncSession):
    service = IdentityService(db_session)
    await service.register("carla@example.com", "s3nha-forte", "Teste")

    with pytest.raises(ConflictError):
        await service.register("carla@example.com", "outra-senha", "Teste")


@pytest.mark.asyncio
async def test_register_rejects_email_differing_only_by_case(db_session: AsyncSession):
    """Regressão A19: "C@exemplo.com" e "c@exemplo.com" não podem virar duas
    contas — sem normalização/comparação case-insensitive, só a grafia
    exata usada no cadastro (que varia conforme autocapitalização do
    teclado do celular) funcionava para logar depois."""
    service = IdentityService(db_session)
    await service.register("carla-case@example.com", "s3nha-forte", "Teste")

    with pytest.raises(ConflictError):
        await service.register("Carla-Case@Example.com", "outra-senha", "Teste")


@pytest.mark.asyncio
async def test_authenticate_is_case_insensitive_for_the_email(db_session: AsyncSession):
    service = IdentityService(db_session)
    await service.register("Carla-Login@Example.com", "s3nha-forte", "Teste")

    authenticated = await service.authenticate("carla-login@example.com", "s3nha-forte")
    assert authenticated.email == "carla-login@example.com"


@pytest.mark.asyncio
async def test_session_issuance_and_validation(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("daniel@example.com", "s3nha-forte", "Teste")

    token = await service.issue_session(user)
    current = await service.get_current_user(token)
    assert current.id == user.id


@pytest.mark.asyncio
async def test_revoked_session_is_rejected(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("eva@example.com", "s3nha-forte", "Teste")
    token = await service.issue_session(user)

    await service.revoke_session(token)

    # Regressão A7: get_current_user precisa levantar especificamente
    # SessionExpiredError (code="session_expired") — é o único código que o
    # cliente (packages/app-core/src/api.rs) trata como "derrube a sessão
    # local"; um UnauthorizedError genérico de qualquer outro endpoint
    # autenticado (ex.: código de MFA errado) não pode disparar o mesmo logout.
    with pytest.raises(SessionExpiredError):
        await service.get_current_user(token)


@pytest.mark.asyncio
async def test_unknown_token_is_rejected(db_session: AsyncSession):
    service = IdentityService(db_session)

    with pytest.raises(SessionExpiredError):
        await service.get_current_user("token-que-nunca-existiu")


@pytest.mark.asyncio
async def test_password_reset_changes_password_and_revokes_sessions(db_session: AsyncSession):
    service = IdentityService(db_session)
    user = await service.register("flavia@example.com", "s3nha-antiga", "Teste")
    old_session_token = await service.issue_session(user)

    reset_token = await service.start_password_reset("flavia@example.com")
    assert reset_token is not None

    await service.confirm_password_reset(reset_token, "s3nha-nova")

    # A sessão aberta antes da troca de senha é revogada por segurança.
    with pytest.raises(SessionExpiredError):
        await service.get_current_user(old_session_token)

    with pytest.raises(UnauthorizedError):
        await service.authenticate("flavia@example.com", "s3nha-antiga")

    authenticated = await service.authenticate("flavia@example.com", "s3nha-nova")
    assert authenticated.id == user.id


@pytest.mark.asyncio
async def test_password_reset_start_does_not_reveal_unknown_email(db_session: AsyncSession):
    service = IdentityService(db_session)

    reset_token = await service.start_password_reset("nunca-existiu@example.com")
    assert reset_token is None


@pytest.mark.asyncio
async def test_password_reset_token_cannot_be_reused(db_session: AsyncSession):
    service = IdentityService(db_session)
    await service.register("gustavo@example.com", "s3nha-antiga", "Teste")
    reset_token = await service.start_password_reset("gustavo@example.com")

    await service.confirm_password_reset(reset_token, "s3nha-nova")

    with pytest.raises(UnauthorizedError):
        await service.confirm_password_reset(reset_token, "outra-senha")


@pytest.mark.asyncio
async def test_confirming_one_reset_token_invalidates_other_outstanding_tokens(db_session: AsyncSession):
    """Regressão A19: pedir "esqueci minha senha" mais de uma vez gera um
    token novo a cada vez, mas nunca invalidava os anteriores — qualquer
    link de reset antigo ainda não expirado (ex.: um e-mail velho
    reencontrado por quem não deveria) continuava podendo trocar a senha
    de novo, mesmo bem depois de um dos tokens já ter sido usado."""
    service = IdentityService(db_session)
    await service.register("helena@example.com", "s3nha-antiga", "Teste")
    first_token = await service.start_password_reset("helena@example.com")
    second_token = await service.start_password_reset("helena@example.com")

    await service.confirm_password_reset(second_token, "s3nha-nova")

    with pytest.raises(UnauthorizedError):
        await service.confirm_password_reset(first_token, "senha-de-invasor")


@pytest.mark.asyncio
async def test_concurrent_confirmations_of_the_same_reset_token_only_one_succeeds(engine):
    """Regressão A19: o consumo precisa ser ATÔMICO (`UPDATE ... RETURNING`
    numa única instrução) — a versão antiga lia o token, conferia
    `consumed_at is None` em Python e só depois escrevia, deixando uma
    janela em que duas requisições concorrentes com o MESMO token líam
    "ainda não usado" antes de qualquer uma escrever, e as duas trocavam a
    senha. Usa conexões independentes de verdade (ver
    test_payments_concurrency_integration.py) — uma única `db_session`
    (uma transação só) não reproduziria a corrida real."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as setup:
        identity = IdentityService(setup)
        await identity.register("isabela-corrida@example.com", "s3nha-antiga", "Teste")
        reset_token = await identity.start_password_reset("isabela-corrida@example.com")
        await setup.commit()

    async def _attempt(new_password: str) -> str:
        async with session_factory() as session:
            try:
                await IdentityService(session).confirm_password_reset(reset_token, new_password)
                await session.commit()
                return "ok"
            except UnauthorizedError:
                await session.rollback()
                return "rejected"

    results = await asyncio.gather(_attempt("senha-um-nova"), _attempt("senha-dois-nova"))
    assert sorted(results) == ["ok", "rejected"]


@pytest.mark.asyncio
async def test_revoke_all_sessions_invalidates_every_device(db_session: AsyncSession):
    """Regressão A8: "Sair de todos os dispositivos" precisa derrubar TODAS
    as sessões ativas do usuário, não só uma."""
    service = IdentityService(db_session)
    user = await service.register("helio@example.com", "s3nha-forte", "Teste")
    token_a = await service.issue_session(user)
    token_b = await service.issue_session(user)

    await service.get_current_user(token_a)
    await service.get_current_user(token_b)

    await service.revoke_all_sessions(user)

    with pytest.raises(SessionExpiredError):
        await service.get_current_user(token_a)
    with pytest.raises(SessionExpiredError):
        await service.get_current_user(token_b)


@pytest.mark.asyncio
async def test_delete_expired_auth_records_keeps_valid_ones(db_session: AsyncSession):
    """D10: sessões, desafios de MFA e tokens de reset vencidos/consumidos
    só deixavam de ser aceitos, nunca eram removidos do banco."""
    service = IdentityService(db_session)
    user = await service.register("limpeza@example.com", "s3nha-forte", "Teste")
    now = utcnow()
    before = now - datetime.timedelta(days=7)

    live_token = await service.issue_session(user)
    db_session.add(
        UserSession(user_id=user.id, token_hash="expirada", expires_at=now - datetime.timedelta(days=10))
    )
    db_session.add(
        MfaChallenge(user_id=user.id, challenge_token_hash="desafio-vivo", expires_at=now + datetime.timedelta(minutes=5))
    )
    db_session.add(
        MfaChallenge(user_id=user.id, challenge_token_hash="desafio-vencido", expires_at=now - datetime.timedelta(days=10))
    )
    db_session.add(
        PasswordResetToken(user_id=user.id, token_hash="reset-vivo", expires_at=now + datetime.timedelta(minutes=5))
    )
    db_session.add(
        PasswordResetToken(user_id=user.id, token_hash="reset-vencido", expires_at=now - datetime.timedelta(days=10))
    )
    await db_session.flush()

    sessions_deleted = await SessionRepository(db_session).delete_expired(before)
    challenges_deleted = await MfaChallengeRepository(db_session).delete_expired(before)
    reset_tokens_deleted = await PasswordResetRepository(db_session).delete_expired(before)
    await db_session.flush()

    assert sessions_deleted == 1
    assert challenges_deleted == 1
    assert reset_tokens_deleted == 1
    await service.get_current_user(live_token)
    remaining_challenge = (
        await db_session.execute(select(MfaChallenge.challenge_token_hash))
    ).scalars().all()
    assert remaining_challenge == ["desafio-vivo"]
    remaining_reset = (await db_session.execute(select(PasswordResetToken.token_hash))).scalars().all()
    assert remaining_reset == ["reset-vivo"]
