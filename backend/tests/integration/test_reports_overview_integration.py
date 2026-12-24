from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.service import IdentityService
from app.modules.planning.service import PlanningService
from app.modules.reports.service import DashboardService
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


@pytest.mark.asyncio
async def test_monthly_overview_flags_month_with_lower_expense_as_positive(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("report-a@example.com", "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)

    today = date.today()
    for i in range(1, 6):
        await transactions.record_expense(
            user.id, f"Gasto mês -{i}", add_months(today, -i), Decimal("1000.00"), wallet.id, expense_account.id
        )
    await transactions.record_expense(
        user.id, "Gasto mês atual", today, Decimal("100.00"), wallet.id, expense_account.id
    )

    dashboard = DashboardService(db_session)
    overview = await dashboard.monthly_overview(user.id, months=6)

    assert len(overview.months) == 6
    assert overview.months[-1].expense == Decimal("100.00")
    assert any(h.tone == "positive" and "menor gasto" in h.title for h in overview.highlights)


@pytest.mark.asyncio
async def test_monthly_overview_flags_red_month(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("report-b@example.com", "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)

    today = date.today()
    await transactions.record_expense(
        user.id, "Gasto alto", today, Decimal("500.00"), wallet.id, expense_account.id
    )

    dashboard = DashboardService(db_session)
    overview = await dashboard.monthly_overview(user.id, months=6)

    assert any(h.tone == "negative" for h in overview.highlights)


@pytest.mark.asyncio
async def test_monthly_overview_flags_category_over_budget(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("report-c@example.com", "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Lazer", CategoryKind.EXPENSE)
    planning = PlanningService(db_session)

    today = date.today()
    await planning.set_budget(user.id, category.id, today, Decimal("100.00"))
    await transactions.record_expense(
        user.id, "Show", today, Decimal("200.00"), wallet.id, expense_account.id, category.id
    )

    dashboard = DashboardService(db_session)
    overview = await dashboard.monthly_overview(user.id, months=6)

    category_names = [c.category for c in overview.category_breakdown]
    assert "Lazer" in category_names
    assert any("Lazer" in h.title and "orçamento" in h.title for h in overview.highlights)


@pytest.mark.asyncio
async def test_monthly_overview_with_no_data_has_empty_highlights(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("report-d@example.com", "s3nha-forte", "Teste")

    dashboard = DashboardService(db_session)
    overview = await dashboard.monthly_overview(user.id, months=6)

    assert len(overview.months) == 6
    assert overview.category_breakdown == []
