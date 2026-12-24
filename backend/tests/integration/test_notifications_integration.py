import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.identity.service import IdentityService
from app.modules.notifications.domain import NotificationKind, period_scoped_id
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.notifications.repository import NotificationPreferenceRepository
from app.modules.notifications.service import NotificationService
from app.modules.obligations.service import ObligationService
from app.modules.planning.service import PlanningService
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    return user, ledger, wallet, expense, liability


@pytest.mark.asyncio
async def test_generate_alerts_creates_due_soon_and_overdue(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-a@example.com")
    obligations = ObligationService(db_session)
    today = date.today()

    overdue = await obligations.create_obligation(
        user.id, "Conta vencida", Decimal("100.00"), today - timedelta(days=2), expense.id, liability.id
    )
    upcoming = await obligations.create_obligation(
        user.id, "Conta futura", Decimal("200.00"), today + timedelta(days=3), expense.id, liability.id
    )

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_alerts(user.id)

    by_source = {a.source_id: a for a in alerts}
    assert by_source[overdue.id].kind == NotificationKind.OVERDUE
    assert by_source[upcoming.id].kind == NotificationKind.DUE_SOON


@pytest.mark.asyncio
async def test_generate_alerts_is_idempotent(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-b@example.com")
    obligations = ObligationService(db_session)
    today = date.today()

    await obligations.create_obligation(
        user.id, "Conta futura", Decimal("50.00"), today + timedelta(days=1), expense.id, liability.id
    )

    notifications = NotificationService(db_session)
    first = await notifications.generate_alerts(user.id)
    second = await notifications.generate_alerts(user.id)

    assert len(first) == len(second) == 1


@pytest.mark.asyncio
async def test_negative_balance_triggers_alert(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-c@example.com")

    await ledger.post_entry(
        user.id,
        "Saque",
        date.today(),
        lines=[PostedLine(wallet.id, Decimal("-50.00")), PostedLine(expense.id, Decimal("50.00"))],
    )

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_alerts(user.id)

    negative_alerts = [a for a in alerts if a.kind == NotificationKind.NEGATIVE_BALANCE_RISK]
    assert len(negative_alerts) == 1
    # A17: `source_id` é escopado pela semana ISO (ver period_scoped_id em
    # negative_balance_alert), não mais o `account_id` cru.
    year, week, _ = date.today().isocalendar()
    assert negative_alerts[0].source_id == period_scoped_id(
        "negative-balance", str(wallet.id), f"{year}-W{week:02d}"
    )


@pytest.mark.asyncio
async def test_disabling_preferences_suppresses_new_alerts(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-d@example.com")
    obligations = ObligationService(db_session)
    today = date.today()
    await obligations.create_obligation(
        user.id, "Conta futura", Decimal("50.00"), today + timedelta(days=1), expense.id, liability.id
    )

    notifications = NotificationService(db_session)
    await notifications.update_preferences(user.id, enabled=False)
    alerts = await notifications.generate_alerts(user.id)

    assert alerts == []


@pytest.mark.asyncio
async def test_mark_read_updates_flag(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-e@example.com")
    obligations = ObligationService(db_session)
    today = date.today()
    await obligations.create_obligation(
        user.id, "Conta futura", Decimal("50.00"), today + timedelta(days=1), expense.id, liability.id
    )

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_alerts(user.id)
    assert alerts[0].is_read is False

    updated = await notifications.mark_read(user.id, alerts[0].id)
    assert updated.is_read is True


@pytest.mark.asyncio
async def test_custom_horizon_excludes_far_away_obligations(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-f@example.com")
    obligations = ObligationService(db_session)
    today = date.today()
    far = await obligations.create_obligation(
        user.id, "Conta distante", Decimal("10.00"), today + timedelta(days=20), expense.id, liability.id
    )

    notifications = NotificationService(db_session)
    await notifications.update_preferences(user.id, due_soon_horizon_days=5)
    alerts = await notifications.generate_alerts(user.id)

    assert all(a.source_id != far.id for a in alerts)


@pytest.mark.asyncio
async def test_weekly_alerts_flag_over_budget_and_rising_trend(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-g@example.com")
    transactions = TransactionService(db_session)
    planning = PlanningService(db_session)
    category = await transactions.create_category(user.id, "Lazer", CategoryKind.EXPENSE)
    today = date.today()
    month_start = today.replace(day=1)

    await planning.set_budget(user.id, category.id, month_start, Decimal("200.00"))
    await transactions.record_expense(
        user.id, "Cinema antigo", add_months(today, -1), Decimal("30.00"), wallet.id, expense.id, category.id
    )
    await transactions.record_expense(
        user.id, "Cinema", today, Decimal("449.40"), wallet.id, expense.id, category.id
    )

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_weekly_alerts(user.id)

    kinds = {a.kind for a in alerts}
    assert NotificationKind.BUDGET_OVER in kinds
    assert NotificationKind.SPENDING_TREND_UP in kinds


@pytest.mark.asyncio
async def test_weekly_alerts_flag_budget_near_limit(db_session: AsyncSession):
    """U7: o tutorial promete aviso quando o orçamento está "perto de
    estourar" (BudgetStatus.WARNING, >= 90% do orçado) — sem BUDGET_NEAR,
    só existia alerta para quando já tinha estourado."""
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-near@example.com")
    transactions = TransactionService(db_session)
    planning = PlanningService(db_session)
    category = await transactions.create_category(user.id, "Mercado", CategoryKind.EXPENSE)
    today = date.today()
    month_start = today.replace(day=1)

    await planning.set_budget(user.id, category.id, month_start, Decimal("200.00"))
    await transactions.record_expense(
        user.id, "Compra do mês", today, Decimal("190.00"), wallet.id, expense.id, category.id
    )

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_weekly_alerts(user.id)

    kinds = {a.kind for a in alerts}
    assert NotificationKind.BUDGET_NEAR in kinds
    assert NotificationKind.BUDGET_OVER not in kinds


@pytest.mark.asyncio
async def test_weekly_alerts_disabled_by_preference(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-h@example.com")
    transactions = TransactionService(db_session)
    planning = PlanningService(db_session)
    category = await transactions.create_category(user.id, "Lazer", CategoryKind.EXPENSE)
    today = date.today()

    await planning.set_budget(user.id, category.id, today.replace(day=1), Decimal("200.00"))
    await transactions.record_expense(
        user.id, "Cinema", today, Decimal("449.40"), wallet.id, expense.id, category.id
    )

    notifications = NotificationService(db_session)
    await notifications.update_preferences(user.id, weekly_enabled=False)
    alerts = await notifications.generate_weekly_alerts(user.id)

    assert all(a.kind != NotificationKind.BUDGET_OVER for a in alerts)


@pytest.mark.asyncio
async def test_monthly_alerts_summarize_previous_month_only(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-i@example.com")
    income_account = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    transactions = TransactionService(db_session)
    today = date.today()
    previous_month = add_months(today.replace(day=1), -1)

    await transactions.record_income(
        user.id, "Salário", previous_month, Decimal("6500.00"), wallet.id, income_account.id
    )
    await transactions.record_expense(
        user.id, "Mercado", previous_month, Decimal("820.40"), wallet.id, expense.id
    )
    # Transação do mês corrente não deve aparecer no fechamento do mês anterior.
    await transactions.record_expense(user.id, "Mercado", today, Decimal("999.00"), wallet.id, expense.id)

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_monthly_alerts(user.id)

    [month_closed] = [a for a in alerts if a.kind == NotificationKind.MONTH_CLOSED]
    # A17: a mensagem usa formatação brasileira (separador de milhar ".",
    # decimal ",") — ver _format_brl em notifications/domain.py.
    assert "R$ 6.500,00" in month_closed.message
    assert "R$ 820,40" in month_closed.message
    assert "999" not in month_closed.message


@pytest.mark.asyncio
async def test_monthly_alerts_flag_goal_off_track(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-j@example.com")
    planning = PlanningService(db_session)
    today = date.today()

    goal = await planning.create_goal(user.id, "Viagem", Decimal("12000.00"), add_months(today, 1))
    await planning.add_contribution(user.id, goal.id, Decimal("100.00"), today)

    notifications = NotificationService(db_session)
    alerts = await notifications.generate_monthly_alerts(user.id)

    off_track = [a for a in alerts if a.kind == NotificationKind.GOAL_OFF_TRACK]
    assert len(off_track) == 1
    assert off_track[0].source_id is not None


@pytest.mark.asyncio
async def test_quiet_hours_suppress_alert_creation(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-k@example.com")
    obligations = ObligationService(db_session)
    today = date.today()
    await obligations.create_obligation(
        user.id, "Conta futura", Decimal("50.00"), today + timedelta(days=1), expense.id, liability.id
    )

    notifications = NotificationService(db_session)
    # A17: o horário silencioso é calculado no fuso do usuário (padrão
    # America/Sao_Paulo), não em UTC — a janela de teste precisa ser
    # calculada no mesmo fuso para não depender de em que hora UTC a
    # suíte roda.
    current_hour = datetime.now(ZoneInfo("America/Sao_Paulo")).hour
    # Janela de 24h cobrindo a hora atual, garantindo que o teste esteja
    # sempre dentro do horário silencioso independente de quando rodar.
    await notifications.update_preferences(
        user.id, quiet_hours_start=current_hour, quiet_hours_end=(current_hour + 1) % 24
    )

    alerts = await notifications.generate_alerts(user.id)

    assert alerts == []


@pytest.mark.asyncio
async def test_clearing_quiet_hours_with_explicit_null_actually_clears_it(db_session: AsyncSession):
    """Regressão A17: apagar o horário silencioso exibia "Preferências
    salvas.", mas o servidor mantinha 22h/7h — `if valor is not None`
    descartava silenciosamente a tentativa de limpar (enviar `null`), já
    que isso era indistinguível de "campo não enviado". `quiet_hours_start
    =None` passado explicitamente (não omitido) precisa gravar `None` de
    verdade."""
    user, *_rest = await _setup(db_session, "notif-clear-quiet@example.com")
    notifications = NotificationService(db_session)

    await notifications.update_preferences(user.id, quiet_hours_start=22, quiet_hours_end=7)
    preference = await notifications.get_preferences(user.id)
    assert preference.quiet_hours_start == 22
    assert preference.quiet_hours_end == 7

    cleared = await notifications.update_preferences(user.id, quiet_hours_start=None, quiet_hours_end=None)
    assert cleared.quiet_hours_start is None
    assert cleared.quiet_hours_end is None


@pytest.mark.asyncio
async def test_max_alerts_per_day_caps_creation(db_session: AsyncSession):
    user, ledger, wallet, expense, liability = await _setup(db_session, "notif-l@example.com")
    obligations = ObligationService(db_session)
    today = date.today()
    for i in range(5):
        await obligations.create_obligation(
            user.id, f"Conta {i}", Decimal("10.00"), today + timedelta(days=1), expense.id, liability.id
        )

    notifications = NotificationService(db_session)
    await notifications.update_preferences(user.id, max_alerts_per_day=2)
    alerts = await notifications.generate_alerts(user.id)

    assert len(alerts) == 2


@pytest.mark.asyncio
async def test_concurrent_get_or_create_preferences_does_not_violate_unique_constraint(engine: AsyncEngine):
    """Regressão: a tela de Alertas dispara GET /notifications e
    GET /notifications/preferences ao mesmo tempo. Para um usuário que ainda
    não tem NotificationPreference, as duas requisições concorrentes viam
    'nenhuma preferência' (o SELECT de uma não enxerga o INSERT ainda não
    commitado da outra) e as duas tentavam inserir, violando a unique
    constraint em user_id (HTTP 500).

    Controla duas transações reais explicitamente (em vez de confiar na
    sorte do agendamento do asyncio, que não reproduzia a falha de forma
    confiável): a sessão A insere e mantém a transação aberta sem commitar;
    enquanto isso a sessão B tenta o mesmo get_or_create — seu INSERT...ON
    CONFLICT precisa ficar bloqueado esperando a trava de A em vez de
    enxergar 'nenhuma preferência' e tentar inserir por conta própria."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with session_factory() as setup_session:
        identity = IdentityService(setup_session)
        user = await identity.register("notif-race@example.com", "s3nha-forte", "Teste")
        user_id = user.id
        await setup_session.commit()

    session_a = session_factory()
    try:
        preference_a = await NotificationPreferenceRepository(session_a).get_or_create(user_id)
        # Transação A permanece aberta e não commitada: a trava da linha
        # inserida continua ativa.

        async def attempt_b() -> NotificationPreference:
            async with session_factory() as session_b:
                preference = await NotificationPreferenceRepository(session_b).get_or_create(user_id)
                await session_b.commit()
                return preference

        task_b = asyncio.create_task(attempt_b())
        await asyncio.sleep(0.2)  # dá tempo da sessão B enviar o INSERT e bloquear na trava de A
        await session_a.commit()  # libera a trava; B deve resolver sem erro
        preference_b = await task_b
    finally:
        await session_a.close()

    assert preference_a.id == preference_b.id

    async with session_factory() as session:
        result = await session.execute(
            select(func.count())
            .select_from(NotificationPreference)
            .where(NotificationPreference.user_id == user_id)
        )
        assert result.scalar_one() == 1


@pytest.mark.asyncio
async def test_concurrent_generate_alerts_does_not_duplicate_or_500(engine: AsyncEngine):
    """Regressão A17: 6 aberturas simultâneas de /notifications, com um
    alerta novo por gerar, davam 5 erros 500 (`uq_notification_dedup`) — a
    checagem de dedup em memória (SELECT das chaves existentes) não via o
    INSERT ainda não commitado de uma chamada concorrente, e a segunda
    tentativa de `INSERT` quebrava a unique constraint. Agora
    `NotificationRepository.try_add` usa `ON CONFLICT DO NOTHING`: a
    segunda chamada espera a trava da primeira e simplesmente não duplica,
    em vez de estourar."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with session_factory() as setup_session:
        identity = IdentityService(setup_session)
        user = await identity.register("notif-alert-race@example.com", "s3nha-forte", "Teste")
        ledger = LedgerService(setup_session)
        expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
        liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
        obligations = ObligationService(setup_session)
        await obligations.create_obligation(
            user.id, "Aluguel atrasado", Decimal("1000.00"), date.today() - timedelta(days=1), expense.id, liability.id
        )
        user_id = user.id
        await setup_session.commit()

    session_a = session_factory()
    try:
        notifications_a = NotificationService(session_a)
        alerts_a = await notifications_a.generate_alerts(user_id)
        assert len(alerts_a) == 1
        # Transação A permanece aberta e não commitada: a trava da linha
        # recém-inserida continua ativa.

        async def attempt_b() -> list:
            async with session_factory() as session_b:
                alerts = await NotificationService(session_b).generate_alerts(user_id)
                await session_b.commit()
                return alerts

        task_b = asyncio.create_task(attempt_b())
        await asyncio.sleep(0.2)
        await session_a.commit()
        alerts_b = await task_b
    finally:
        await session_a.close()

    assert len(alerts_b) == 1

    async with session_factory() as session:
        result = await session.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.kind == NotificationKind.OVERDUE)
        )
        assert result.scalar_one() == 1
