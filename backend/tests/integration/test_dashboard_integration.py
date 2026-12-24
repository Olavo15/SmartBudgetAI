from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.identity.service import IdentityService
from app.modules.obligations.domain import RecurrenceFrequency
from app.modules.obligations.service import ObligationService
from app.modules.reports.service import DashboardService


@pytest.mark.asyncio
async def test_dashboard_reports_net_worth_and_upcoming_overdue_items(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("dash-a@example.com", "s3nha-forte", "Teste")

    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    salary = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    await ledger.post_entry(
        user.id,
        "Salário recebido",
        date(2026, 11, 1),
        lines=[
            PostedLine(wallet.id, Decimal("3000.00")),
            PostedLine(salary.id, Decimal("-3000.00")),
        ],
    )

    today = date.today()
    obligations = ObligationService(db_session)
    overdue = await obligations.create_obligation(
        user.id, "Conta vencida", Decimal("100.00"), today - timedelta(days=5), expense.id, liability.id
    )
    upcoming = await obligations.create_obligation(
        user.id, "Conta futura", Decimal("200.00"), today + timedelta(days=10), expense.id, liability.id
    )
    far_away = await obligations.create_obligation(
        user.id, "Conta distante", Decimal("300.00"), today + timedelta(days=90), expense.id, liability.id
    )

    dashboard = DashboardService(db_session)
    result = await dashboard.build_dashboard(user.id, horizon_days=30)

    # Regressão A15: o patrimônio líquido de HOJE só pode contar o que já
    # aconteceu até hoje — "Conta futura" (+10 dias) e "Conta distante"
    # (+90 dias) aparecem em `upcoming` (são avisos do que vem por aí), mas
    # não podem descontar do patrimônio ATUAL ainda.
    assert result.net_worth.asset == Decimal("3000.00")
    assert result.net_worth.liability == Decimal("100.00")
    assert result.net_worth.net_worth == Decimal("2900.00")

    upcoming_ids = {item.id for item in result.upcoming}
    assert overdue.id in upcoming_ids
    assert upcoming.id in upcoming_ids
    assert far_away.id not in upcoming_ids
    assert result.overdue_count == 1


@pytest.mark.asyncio
async def test_net_worth_history_reflects_balance_at_end_of_each_month(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("dash-b@example.com", "s3nha-forte", "Teste")

    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    income = await ledger.create_account(user.id, "Salário", AccountType.INCOME)

    today = date.today()
    two_months_ago = add_months(today, -2).replace(day=1)
    await ledger.post_entry(
        user.id,
        "Salário antigo",
        two_months_ago,
        lines=[PostedLine(wallet.id, Decimal("1000.00")), PostedLine(income.id, Decimal("-1000.00"))],
    )
    await ledger.post_entry(
        user.id,
        "Salário deste mês",
        today,
        lines=[PostedLine(wallet.id, Decimal("500.00")), PostedLine(income.id, Decimal("-500.00"))],
    )

    dashboard = DashboardService(db_session)
    history = await dashboard.net_worth_history(user.id, months=6)

    assert len(history) == 6
    assert history[-1].asset == Decimal("1500.00")
    index_two_months_ago = next(
        i for i, point in enumerate(history) if point.month == two_months_ago.replace(day=1)
    )
    assert history[index_two_months_ago].asset == Decimal("1000.00")


@pytest.mark.asyncio
async def test_net_worth_today_is_not_discounted_by_future_rent_obligations(db_session: AsyncSession):
    """Regressão A15 (cenário exato do relatório): gerar 12 meses de
    aluguel futuro de uma vez (via regra recorrente) não pode derrubar o
    patrimônio líquido de HOJE — só as parcelas já vencidas contam."""
    identity = IdentityService(db_session)
    user = await identity.register("dash-c@example.com", "s3nha-forte", "Teste")

    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET, initial_balance=Decimal("6000.00"))
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)

    obligations = ObligationService(db_session)
    today = date.today()
    rule = await obligations.create_rule(
        user.id, "Aluguel", Decimal("1000.00"), RecurrenceFrequency.MONTHLY, today, expense.id, liability.id
    )
    await obligations.generate_occurrences(user.id, rule.id, up_to=add_months(today, 11))

    dashboard = DashboardService(db_session)
    result = await dashboard.build_dashboard(user.id, horizon_days=30)

    # Só a parcela de HOJE (a primeira ocorrência, devida agora) desconta o
    # patrimônio atual — as outras 11 meses futuros não, mesmo já geradas.
    assert result.net_worth.asset == Decimal("6000.00")
    assert result.net_worth.liability == Decimal("1000.00")
    assert result.net_worth.net_worth == Decimal("5000.00")
