from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.service import IdentityService
from app.modules.planning.domain import BudgetStatus
from app.modules.planning.service import PlanningService
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Lazer", CategoryKind.EXPENSE)
    return user, wallet, expense_account, category, transactions


@pytest.mark.asyncio
async def test_set_budget_and_summary_tracks_spending(db_session: AsyncSession):
    user, wallet, expense_account, category, transactions = await _setup(db_session, "plan-a@example.com")
    planning = PlanningService(db_session)
    month = date(2026, 11, 1)

    await planning.set_budget(user.id, category.id, month, Decimal("400.00"))
    await transactions.record_expense(
        user.id, "Cinema", date(2026, 11, 10), Decimal("510.00"), wallet.id, expense_account.id, category.id
    )

    summary = await planning.get_month_summary(user.id, month)
    assert summary.budgeted_total == Decimal("400.00")
    assert summary.spent_total == Decimal("510.00")
    assert summary.categories[0].status == BudgetStatus.OVER


@pytest.mark.asyncio
async def test_budget_excludes_other_months(db_session: AsyncSession):
    user, wallet, expense_account, category, transactions = await _setup(db_session, "plan-b@example.com")
    planning = PlanningService(db_session)

    await planning.set_budget(user.id, category.id, date(2026, 11, 1), Decimal("400.00"))
    await transactions.record_expense(
        user.id, "Compra fora do mês", date(2026, 12, 5), Decimal("100.00"), wallet.id, expense_account.id, category.id
    )

    summary = await planning.get_month_summary(user.id, date(2026, 11, 1))
    assert summary.spent_total == Decimal("0")


@pytest.mark.asyncio
async def test_set_budget_upserts_existing_value(db_session: AsyncSession):
    user, wallet, expense_account, category, transactions = await _setup(db_session, "plan-c@example.com")
    planning = PlanningService(db_session)
    month = date(2026, 11, 1)

    await planning.set_budget(user.id, category.id, month, Decimal("400.00"))
    await planning.set_budget(user.id, category.id, month, Decimal("600.00"))

    summary = await planning.get_month_summary(user.id, month)
    assert len(summary.categories) == 1
    assert summary.categories[0].budget.budgeted_amount == Decimal("600.00")


@pytest.mark.asyncio
async def test_set_budget_rejects_non_positive_amount(db_session: AsyncSession):
    user, wallet, expense_account, category, transactions = await _setup(db_session, "plan-d@example.com")
    planning = PlanningService(db_session)

    with pytest.raises(ValidationAppError):
        await planning.set_budget(user.id, category.id, date(2026, 11, 1), Decimal("0.00"))


@pytest.mark.asyncio
async def test_create_goal_and_add_contribution_updates_progress(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("plan-e@example.com", "s3nha-forte", "Teste")
    planning = PlanningService(db_session)

    goal = await planning.create_goal(user.id, "Reserva de emergência", Decimal("15000.00"), date(2027, 10, 1))
    await planning.add_contribution(user.id, goal.id, Decimal("6200.00"), date(2026, 11, 1))

    [progress] = await planning.list_goals(user.id, date(2026, 11, 29))
    assert progress.goal.current_amount == Decimal("6200.00")
    assert progress.projected_completion is not None


@pytest.mark.asyncio
async def test_add_contribution_rejects_non_positive_amount(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("plan-f@example.com", "s3nha-forte", "Teste")
    planning = PlanningService(db_session)
    goal = await planning.create_goal(user.id, "Viagem", Decimal("5000.00"))

    with pytest.raises(ValidationAppError):
        await planning.add_contribution(user.id, goal.id, Decimal("0.00"), date(2026, 11, 1))


@pytest.mark.asyncio
async def test_delete_budget_removes_it_from_summary(db_session: AsyncSession):
    """U14: não havia como excluir um orçamento de categoria já definido,
    só sobrescrever o valor."""
    user, wallet, expense_account, category, transactions = await _setup(db_session, "plan-g@example.com")
    planning = PlanningService(db_session)
    month = date(2026, 11, 1)
    budget = await planning.set_budget(user.id, category.id, month, Decimal("300.00"))

    await planning.delete_budget(user.id, budget.id)

    summary = await planning.get_month_summary(user.id, month)
    assert summary.categories == []


@pytest.mark.asyncio
async def test_delete_goal_removes_it_and_its_contributions(db_session: AsyncSession):
    """U14: excluir uma meta com aportes já lançados não podia quebrar com
    um erro de integridade cru (a FK de goal_contributions não tem
    ON DELETE CASCADE)."""
    identity = IdentityService(db_session)
    user = await identity.register("plan-h@example.com", "s3nha-forte", "Teste")
    planning = PlanningService(db_session)
    goal = await planning.create_goal(user.id, "Viagem", Decimal("5000.00"))
    await planning.add_contribution(user.id, goal.id, Decimal("1000.00"), date(2026, 11, 1))

    await planning.delete_goal(user.id, goal.id)

    assert await planning.list_goals(user.id, date(2026, 11, 29)) == []


@pytest.mark.asyncio
async def test_undo_last_contribution_reverts_current_amount(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("plan-i@example.com", "s3nha-forte", "Teste")
    planning = PlanningService(db_session)
    goal = await planning.create_goal(user.id, "Viagem", Decimal("5000.00"))
    await planning.add_contribution(user.id, goal.id, Decimal("1000.00"), date(2026, 11, 1))
    await planning.add_contribution(user.id, goal.id, Decimal("500.00"), date(2026, 11, 15))

    updated = await planning.undo_last_contribution(user.id, goal.id)

    assert updated.current_amount == Decimal("1000.00")


@pytest.mark.asyncio
async def test_undo_last_contribution_without_any_contribution_fails(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("plan-j@example.com", "s3nha-forte", "Teste")
    planning = PlanningService(db_session)
    goal = await planning.create_goal(user.id, "Viagem", Decimal("5000.00"))

    with pytest.raises(ValidationAppError):
        await planning.undo_last_contribution(user.id, goal.id)
