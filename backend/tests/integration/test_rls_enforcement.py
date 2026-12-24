"""Testes de isolamento real de Row-Level Security: conectam como a role
restrita de verdade (não a role dona das tabelas usada por `db_session`) e
provam, no próprio banco, que um usuário não enxerga nem escreve linhas de
outro — uma linha de defesa independente da checagem de propriedade já
testada na camada de aplicação (ex.: test_accounts_integration.py)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.rls_context import set_rls_user
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.identity.service import IdentityService


async def _create_two_users_with_accounts(engine: AsyncEngine):
    """Insere os dados de teste usando uma sessão com commit de verdade
    (ligada diretamente ao `engine`, não à transação externa de `db_session`
    que é revertida no fim do teste) — os testes de RLS precisam que outra
    conexão (a role restrita, via `rls_session_factory`) realmente enxergue
    essas linhas no banco."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as session:
        identity = IdentityService(session)
        user_a = await identity.register("rls-a@example.com", "s3nha-forte", "A")
        user_b = await identity.register("rls-b@example.com", "s3nha-forte", "B")

        ledger = LedgerService(session)
        account_a = await ledger.create_account(user_a.id, "Conta de A", AccountType.ASSET)
        account_b = await ledger.create_account(user_b.id, "Conta de B", AccountType.ASSET)

        expense_a = await ledger.create_account(user_a.id, "Despesas de A", AccountType.EXPENSE)
        entry = await ledger.post_entry(
            user_a.id,
            "Compra de A",
            date.today(),
            lines=[
                PostedLine(expense_a.id, Decimal("50.00")),
                PostedLine(account_a.id, Decimal("-50.00")),
            ],
        )
        await session.commit()
    return user_a, user_b, account_a, account_b, entry


@pytest.mark.asyncio
async def test_user_sees_only_own_accounts_under_rls(
    engine: AsyncEngine, rls_session_factory: async_sessionmaker[AsyncSession]
):
    user_a, user_b, account_a, account_b, _entry = await _create_two_users_with_accounts(engine)

    async with rls_session_factory() as rls_session:
        await set_rls_user(rls_session, user_a.id)
        result = await rls_session.execute(text("SELECT id, name FROM accounts ORDER BY name"))
        rows = result.all()

    visible_ids = {row.id for row in rows}

    # Compara com a visão "verdadeira" (role dona, sem RLS) das contas de A
    # em vez de fixar a contagem: o cadastro agora cria contas padrão
    # automaticamente (ver IdentityService._bootstrap_default_ledger), e
    # fixar "2" aqui faria este teste quebrar a cada mudança no número de
    # contas que o bootstrap cria — o que importa pra RLS é que A veja
    # exatamente as contas de A, nem mais nem menos, nunca as de B.
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as owner_session:
        owner_result = await owner_session.execute(
            text("SELECT id FROM accounts WHERE user_id = :user_id"), {"user_id": str(user_a.id)}
        )
        expected_ids = {row.id for row in owner_result.all()}

    assert visible_ids == expected_ids
    assert account_a.id in visible_ids
    assert account_b.id not in visible_ids


@pytest.mark.asyncio
async def test_user_cannot_see_another_users_account_by_id(
    engine: AsyncEngine, rls_session_factory: async_sessionmaker[AsyncSession]
):
    user_a, user_b, account_a, account_b, _entry = await _create_two_users_with_accounts(engine)

    async with rls_session_factory() as rls_session:
        await set_rls_user(rls_session, user_b.id)
        result = await rls_session.execute(text("SELECT id FROM accounts WHERE id = :id"), {"id": str(account_a.id)})
        rows = result.all()

    assert rows == []


@pytest.mark.asyncio
async def test_no_rls_context_denies_everything_by_default(
    engine: AsyncEngine, rls_session_factory: async_sessionmaker[AsyncSession]
):
    await _create_two_users_with_accounts(engine)

    async with rls_session_factory() as rls_session:
        # Nenhum set_rls_user chamado de propósito.
        result = await rls_session.execute(text("SELECT id FROM accounts"))
        rows = result.all()

    assert rows == []


@pytest.mark.asyncio
async def test_cannot_insert_row_owned_by_another_user(
    engine: AsyncEngine, rls_session_factory: async_sessionmaker[AsyncSession]
):
    user_a, user_b, _account_a, _account_b, _entry = await _create_two_users_with_accounts(engine)

    async with rls_session_factory() as rls_session:
        await set_rls_user(rls_session, user_b.id)
        with pytest.raises(Exception, match="row-level security"):
            await rls_session.execute(
                text(
                    "INSERT INTO accounts (id, user_id, name, type, currency, is_active, created_at, updated_at) "
                    "VALUES (gen_random_uuid(), :user_id, 'Conta forjada', 'ASSET', 'BRL', true, now(), now())"
                ),
                {"user_id": str(user_a.id)},
            )


@pytest.mark.asyncio
async def test_journal_lines_direct_policy_filters_by_user_id(
    engine: AsyncEngine, rls_session_factory: async_sessionmaker[AsyncSession]
):
    """D3: journal_lines passou a ter política DIRETA (user_id copiado do
    lançamento dono), não mais EXISTS com junção em journal_entries."""
    user_a, user_b, _account_a, _account_b, entry = await _create_two_users_with_accounts(engine)

    async with rls_session_factory() as rls_session:
        await set_rls_user(rls_session, user_a.id)
        result = await rls_session.execute(
            text("SELECT id FROM journal_lines WHERE journal_entry_id = :entry_id"), {"entry_id": str(entry.id)}
        )
        assert len(result.all()) == 2

        await set_rls_user(rls_session, user_b.id)
        result = await rls_session.execute(
            text("SELECT id FROM journal_lines WHERE journal_entry_id = :entry_id"), {"entry_id": str(entry.id)}
        )
        assert result.all() == []


@pytest.mark.asyncio
async def test_rls_context_does_not_survive_commit(
    engine: AsyncEngine, rls_session_factory: async_sessionmaker[AsyncSession]
):
    """Regressão do bug de `POST /planning/goals/{id}/contributions` (ver
    app/modules/planning/routes.py): `set_rls_user` usa `SET LOCAL`, que só
    vale até o fim da transação atual. Uma rota que faça `commit()` e DEPOIS
    rode outra consulta (sem chamar `set_rls_user` de novo) vê a lista
    vazia por negação-padrão — é exatamente isso que este teste prova no
    nível do banco, para impedir qualquer rota futura de reintroduzir o
    padrão "consultar depois do commit"."""
    user_a, _user_b, account_a, _account_b, _entry = await _create_two_users_with_accounts(engine)

    async with rls_session_factory() as rls_session:
        await set_rls_user(rls_session, user_a.id)
        result = await rls_session.execute(text("SELECT id FROM accounts WHERE id = :id"), {"id": str(account_a.id)})
        assert result.all() != []

        await rls_session.commit()

        # Mesma sessão, nova transação implícita — sem chamar set_rls_user
        # de novo, `app.current_user_id` volta a NULL e a política nega tudo.
        result = await rls_session.execute(text("SELECT id FROM accounts WHERE id = :id"), {"id": str(account_a.id)})
        assert result.all() == []


@pytest.mark.asyncio
async def test_journal_lines_user_id_cannot_diverge_from_parent_entry(engine: AsyncEngine):
    """D3: journal_lines.user_id é copiado do lançamento dono para a
    política de RLS comparar direto (sem EXISTS/junção) — a FK composta
    (journal_entry_id, user_id) -> journal_entries (id, user_id) garante
    isso no BANCO, não só por disciplina da aplicação: uma linha com
    user_id de outro usuário (mesmo que journal_entry_id aponte para um
    lançamento de verdade) precisa ser recusada."""
    from sqlalchemy.exc import IntegrityError

    user_a, user_b, _account_a, _account_b, entry = await _create_two_users_with_accounts(engine)

    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO journal_lines "
                    "(id, journal_entry_id, account_id, user_id, amount, currency, created_at, updated_at) "
                    "SELECT gen_random_uuid(), journal_entry_id, account_id, :other_user_id, amount, currency, "
                    "now(), now() FROM journal_lines WHERE journal_entry_id = :entry_id LIMIT 1"
                ),
                {"other_user_id": str(user_b.id), "entry_id": str(entry.id)},
            )
