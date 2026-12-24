from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.behavior.domain import TrendDirection
from app.modules.behavior.service import BehaviorService
from app.modules.identity.service import IdentityService
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService

TODAY = date.today()


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    assinaturas = await transactions.create_category(user.id, "Assinaturas", CategoryKind.EXPENSE)
    return user, wallet, expense_account, transactions, assinaturas


@pytest.mark.asyncio
async def test_detect_recurring_flags_repeated_monthly_expense(db_session: AsyncSession):
    user, wallet, expense_account, transactions, assinaturas = await _setup(db_session, "behavior-a@example.com")

    for i in range(3):
        await transactions.record_expense(
            user.id,
            "Netflix assinatura",
            add_months(TODAY, -i),
            Decimal("39.90"),
            wallet.id,
            expense_account.id,
            assinaturas.id,
        )
    await transactions.record_expense(
        user.id, "Compra avulsa única", TODAY, Decimal("120.00"), wallet.id, expense_account.id, assinaturas.id
    )

    behavior = BehaviorService(db_session)
    patterns = await behavior.detect_recurring_expenses(user.id)

    assert len(patterns) == 1
    assert patterns[0].description == "Netflix assinatura"
    assert patterns[0].occurrences == 3
    assert patterns[0].average_amount == Decimal("39.90")


@pytest.mark.asyncio
async def test_detect_recurring_ignores_one_off_expenses(db_session: AsyncSession):
    user, wallet, expense_account, transactions, assinaturas = await _setup(db_session, "behavior-b@example.com")

    await transactions.record_expense(
        user.id, "Compra avulsa única", TODAY, Decimal("120.00"), wallet.id, expense_account.id, assinaturas.id
    )

    behavior = BehaviorService(db_session)
    patterns = await behavior.detect_recurring_expenses(user.id)

    assert patterns == []


@pytest.mark.asyncio
async def test_category_habits_detects_upward_trend(db_session: AsyncSession):
    user, wallet, expense_account, transactions, assinaturas = await _setup(db_session, "behavior-c@example.com")

    for i in range(1, 4):
        await transactions.record_expense(
            user.id,
            "Gasto mensal",
            add_months(TODAY, -i),
            Decimal("100.00"),
            wallet.id,
            expense_account.id,
            assinaturas.id,
        )
    await transactions.record_expense(
        user.id, "Gasto alto este mês", TODAY, Decimal("300.00"), wallet.id, expense_account.id, assinaturas.id
    )

    behavior = BehaviorService(db_session)
    habits = await behavior.category_habits(user.id, months=4)

    [habit] = [h for h in habits if h.category_name == "Assinaturas"]
    assert habit.current_month_amount == Decimal("300.00")
    assert habit.average_amount == Decimal("100.00")
    assert habit.trend == TrendDirection.UP
