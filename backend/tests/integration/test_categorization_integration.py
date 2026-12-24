from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.categorization.domain import MIN_SAMPLES_FOR_SUGGESTION
from app.modules.categorization.service import CategorizationService
from app.modules.identity.service import IdentityService
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    mercado = await transactions.create_category(user.id, "Mercado", CategoryKind.EXPENSE)
    transporte = await transactions.create_category(user.id, "Transporte", CategoryKind.EXPENSE)
    return user, wallet, expense_account, mercado, transporte


@pytest.mark.asyncio
async def test_suggest_returns_none_before_min_samples(db_session: AsyncSession):
    user, *_rest, mercado, _transporte = await _setup(db_session, "categ-a@example.com")
    categorization = CategorizationService(db_session)

    for _ in range(MIN_SAMPLES_FOR_SUGGESTION - 1):
        await categorization.learn(user.id, "Mercado Extra compras do mes", mercado.id)

    suggestion = await categorization.suggest(user.id, "Mercado Extra compras do mes")
    assert suggestion is None


@pytest.mark.asyncio
async def test_suggest_returns_learned_category_after_min_samples(db_session: AsyncSession):
    user, *_rest, mercado, transporte = await _setup(db_session, "categ-b@example.com")
    categorization = CategorizationService(db_session)

    for _ in range(MIN_SAMPLES_FOR_SUGGESTION):
        await categorization.learn(user.id, "Mercado Extra compras do mes", mercado.id)
    for _ in range(MIN_SAMPLES_FOR_SUGGESTION):
        await categorization.learn(user.id, "Posto Ipiranga gasolina", transporte.id)

    suggestion = await categorization.suggest(user.id, "Mercado Extra compras do mes")
    assert suggestion is not None
    assert suggestion.category_id == mercado.id
    assert suggestion.category_name == "Mercado"
    assert 0.0 < suggestion.confidence <= 1.0


@pytest.mark.asyncio
async def test_suggest_returns_none_without_any_training(db_session: AsyncSession):
    user, *_rest = await _setup(db_session, "categ-c@example.com")
    categorization = CategorizationService(db_session)

    suggestion = await categorization.suggest(user.id, "Qualquer coisa")
    assert suggestion is None


@pytest.mark.asyncio
async def test_learning_persists_across_service_instances(db_session: AsyncSession):
    user, *_rest, mercado, _transporte = await _setup(db_session, "categ-d@example.com")

    for _ in range(MIN_SAMPLES_FOR_SUGGESTION):
        await CategorizationService(db_session).learn(user.id, "Mercado Extra compras", mercado.id)

    suggestion = await CategorizationService(db_session).suggest(user.id, "Mercado Extra compras")
    assert suggestion is not None
    assert suggestion.category_id == mercado.id


@pytest.mark.asyncio
async def test_recategorize_updates_transaction_category(db_session: AsyncSession):
    user, wallet, expense_account, mercado, transporte = await _setup(db_session, "categ-e@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_expense(
        user.id, "Compra avulsa", date(2026, 11, 20), Decimal("89.90"), wallet.id, expense_account.id, mercado.id
    )

    updated = await transactions.recategorize(user.id, transaction.id, transporte.id)

    assert updated.category_id == transporte.id
