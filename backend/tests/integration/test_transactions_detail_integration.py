from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.service import IdentityService
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Itaú corrente", AccountType.ASSET)
    savings = await ledger.create_account(user.id, "Poupança", AccountType.ASSET)
    income_account = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    expense_account = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)
    return user, wallet, savings, income_account, expense_account


@pytest.mark.asyncio
async def test_expense_detail_reports_cash_account_and_category(db_session: AsyncSession):
    user, wallet, _, _, expense_account = await _setup(db_session, "detail-a@example.com")
    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Alimentação", CategoryKind.EXPENSE)

    transaction = await transactions.record_expense(
        user.id, "Mercado Extra", date(2026, 11, 28), Decimal("386.20"), wallet.id, expense_account.id, category.id
    )
    detail = await transactions.get_detail(user.id, transaction)

    assert detail.description == "Mercado Extra"
    assert detail.amount == Decimal("386.20")
    assert detail.account_label == "Itaú corrente"
    assert detail.category_name == "Alimentação"


@pytest.mark.asyncio
async def test_income_detail_reports_destination_account(db_session: AsyncSession):
    user, wallet, _, income_account, _ = await _setup(db_session, "detail-b@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_income(
        user.id, "Freela design", date(2026, 11, 29), Decimal("1200.00"), wallet.id, income_account.id
    )
    detail = await transactions.get_detail(user.id, transaction)

    assert detail.amount == Decimal("1200.00")
    assert detail.account_label == "Itaú corrente"
    assert detail.category_name is None


@pytest.mark.asyncio
async def test_transfer_detail_reports_source_and_destination(db_session: AsyncSession):
    user, wallet, savings, _, _ = await _setup(db_session, "detail-c@example.com")
    transactions = TransactionService(db_session)

    transaction = await transactions.record_transfer(
        user.id, "Transferência para reserva", date(2026, 11, 28), Decimal("1500.00"), wallet.id, savings.id
    )
    detail = await transactions.get_detail(user.id, transaction)

    assert detail.amount == Decimal("1500.00")
    assert detail.account_label == "Itaú corrente → Poupança"


@pytest.mark.asyncio
async def test_list_transactions_detailed_returns_all_in_order(db_session: AsyncSession):
    user, wallet, _, income_account, expense_account = await _setup(db_session, "detail-d@example.com")
    transactions = TransactionService(db_session)

    await transactions.record_income(
        user.id, "Salário", date(2026, 11, 23), Decimal("6650.00"), wallet.id, income_account.id
    )
    await transactions.record_expense(
        user.id, "iFood", date(2026, 11, 27), Decimal("64.90"), wallet.id, expense_account.id
    )

    details = await transactions.list_transactions_detailed(user.id)
    assert len(details) == 2
    assert {d.description for d in details} == {"Salário", "iFood"}
