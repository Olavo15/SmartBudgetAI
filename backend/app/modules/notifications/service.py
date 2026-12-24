import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.core.errors import ForbiddenError, NotFoundError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.behavior.domain import TrendDirection
from app.modules.behavior.service import BehaviorService
from app.modules.cards.service import CardService
from app.modules.debts.service import DebtService
from app.modules.identity.repository import UserRepository
from app.modules.notifications.domain import (
    AlertCandidate,
    DueItem,
    SourceType,
    budget_near_alert,
    budget_over_alert,
    due_item_to_alert,
    goal_off_track_alert,
    in_quiet_hours,
    month_closed_alert,
    negative_balance_alert,
    spending_trend_alert,
)
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.notifications.repository import NotificationPreferenceRepository, NotificationRepository
from app.modules.obligations.domain import ObligationStatus, effective_status
from app.modules.obligations.service import ObligationService
from app.modules.planning.domain import BudgetStatus, first_day_of_month
from app.modules.planning.service import PlanningService
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.service import TransactionService

# A17: sentinela que distingue "campo não enviado" de "campo enviado como
# nulo" — com `None` como default de verdade, `quiet_hours_start=null` no
# corpo da requisição (apagar o horário silencioso) era indistinguível de
# simplesmente não enviar o campo, e `if valor is not None` descartava a
# tentativa de apagar. Ver NotificationRoutes.update_notification_preferences,
# que só passa os campos presentes em `payload.model_fields_set`.
_UNSET = object()


class NotificationService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._preferences = NotificationPreferenceRepository(session)
        self._notifications = NotificationRepository(session)
        self._users = UserRepository(session)
        self._ledger = LedgerService(session)
        self._obligations = ObligationService(session)
        self._debts = DebtService(session)
        self._cards = CardService(session)
        self._behavior = BehaviorService(session)
        self._planning = PlanningService(session)
        self._transactions = TransactionService(session)

    async def get_preferences(self, user_id: uuid.UUID) -> NotificationPreference:
        return await self._preferences.get_or_create(user_id)

    async def update_preferences(
        self,
        user_id: uuid.UUID,
        due_soon_horizon_days: int | object = _UNSET,
        negative_balance_threshold: Decimal | object = _UNSET,
        enabled: bool | object = _UNSET,
        weekly_enabled: bool | object = _UNSET,
        monthly_enabled: bool | object = _UNSET,
        max_alerts_per_day: int | object = _UNSET,
        quiet_hours_start: int | None | object = _UNSET,
        quiet_hours_end: int | None | object = _UNSET,
    ) -> NotificationPreference:
        """A17: cada parâmetro só é aplicado se o CHAMADOR explicitamente o
        passou (ver `_UNSET`) — crucial para `quiet_hours_start`/`_end`, que
        são nulificáveis: `is not None` (a versão antiga) não distinguia
        "não enviado" de "enviado como null" (apagar o horário silencioso),
        e a segunda tentativa era silenciosamente ignorada."""
        preference = await self.get_preferences(user_id)
        if due_soon_horizon_days is not _UNSET:
            preference.due_soon_horizon_days = due_soon_horizon_days
        if negative_balance_threshold is not _UNSET:
            preference.negative_balance_threshold = negative_balance_threshold
        if enabled is not _UNSET:
            preference.enabled = enabled
        if weekly_enabled is not _UNSET:
            preference.weekly_enabled = weekly_enabled
        if monthly_enabled is not _UNSET:
            preference.monthly_enabled = monthly_enabled
        if max_alerts_per_day is not _UNSET:
            preference.max_alerts_per_day = max_alerts_per_day
        if quiet_hours_start is not _UNSET:
            preference.quiet_hours_start = quiet_hours_start
        if quiet_hours_end is not _UNSET:
            preference.quiet_hours_end = quiet_hours_end
        await self._db.flush()
        return preference

    async def _due_items(self, user_id: uuid.UUID, today: date, horizon: date) -> list[DueItem]:
        items: list[DueItem] = []

        for obligation in await self._obligations.list_obligations(user_id):
            status = effective_status(obligation.status, obligation.due_date, today)
            if status not in (ObligationStatus.PENDING, ObligationStatus.OVERDUE):
                continue
            if obligation.due_date > horizon:
                continue
            items.append(
                DueItem(
                    source_type=SourceType.OBLIGATION,
                    source_id=obligation.id,
                    name=obligation.name,
                    amount=obligation.amount,
                    due_date=obligation.due_date,
                    is_overdue=status == ObligationStatus.OVERDUE,
                )
            )

        for installment, debt_name in await self._debts.list_pending_installments_due_by(user_id, horizon):
            items.append(
                DueItem(
                    source_type=SourceType.DEBT_INSTALLMENT,
                    source_id=installment.id,
                    name=f"{debt_name} ({installment.installment_number})",
                    amount=installment.principal_component + installment.interest_component,
                    due_date=installment.due_date,
                    is_overdue=installment.due_date < today,
                )
            )

        for invoice, card_name, outstanding in await self._cards.list_pending_invoices_due_by(user_id, horizon):
            if outstanding <= 0:
                continue
            items.append(
                DueItem(
                    source_type=SourceType.INVOICE,
                    source_id=invoice.id,
                    name=f"Fatura {card_name}",
                    amount=outstanding,
                    due_date=invoice.due_date,
                    is_overdue=invoice.due_date < today,
                )
            )

        return items

    async def _apply_candidates(
        self, user_id: uuid.UUID, candidates: list[AlertCandidate], preference: NotificationPreference
    ) -> None:
        """Aplica deduplicação, horário silencioso e limite diário de forma
        consistente para qualquer um dos três níveis (diário/semanal/mensal)."""
        # A17: "22h às 7h" comparado contra UTC virava "19h às 4h" de
        # verdade em Brasília (UTC-3) — o horário silencioso precisa ser
        # calculado no fuso do USUÁRIO, não no do servidor.
        now_utc = datetime.now(timezone.utc)
        user = await self._users.get_by_id(user_id)
        try:
            user_tz = ZoneInfo(user.timezone) if user is not None else ZoneInfo("America/Sao_Paulo")
        except ZoneInfoNotFoundError:
            user_tz = ZoneInfo("America/Sao_Paulo")
        local_now = now_utc.astimezone(user_tz)
        if in_quiet_hours(local_now.hour, preference.quiet_hours_start, preference.quiet_hours_end):
            return

        since = datetime.combine(date.today(), time.min, tzinfo=timezone.utc)
        created_today = await self._notifications.count_created_since(user_id, since)
        remaining = max(0, preference.max_alerts_per_day - created_today)
        if remaining <= 0:
            return

        # A17: pré-filtro em memória, só para não desperdiçar tentativas de
        # INSERT óbvias dentro desta mesma chamada — a garantia de verdade
        # contra duas chamadas CONCORRENTES é o `ON CONFLICT DO NOTHING` em
        # `try_add` (ver NotificationRepository), não este `set`.
        existing_keys = await self._notifications.get_existing_keys(user_id)
        for candidate in candidates:
            if remaining <= 0:
                break
            key = (candidate.kind, candidate.source_type, candidate.source_id)
            if key in existing_keys:
                continue
            inserted = await self._notifications.try_add(
                Notification(
                    user_id=user_id,
                    kind=candidate.kind,
                    source_type=candidate.source_type,
                    source_id=candidate.source_id,
                    title=candidate.title,
                    message=candidate.message,
                    due_date=candidate.due_date,
                )
            )
            existing_keys.add(key)
            if inserted:
                remaining -= 1

        await self._db.flush()

    async def generate_alerts(self, user_id: uuid.UUID) -> list[Notification]:
        """Nível diário: vencimentos, atrasos e risco de saldo negativo."""
        preference = await self.get_preferences(user_id)
        if not preference.enabled:
            return await self._notifications.list_for_user(user_id)

        today = date.today()
        horizon = today + timedelta(days=preference.due_soon_horizon_days)

        candidates: list[AlertCandidate] = [
            due_item_to_alert(item) for item in await self._due_items(user_id, today, horizon)
        ]

        # A15: saldo negativo é sobre o saldo de HOJE, não um total que
        # inclui lançamentos futuros (obrigações/dívidas com vencimento
        # adiante) — sem o corte de data, uma conta com dinheiro de verdade
        # hoje podia disparar o alerta só por ter contas futuras cadastradas.
        balances = await self._ledger.get_balances_as_of(user_id, today)
        for account in await self._ledger.list_accounts(user_id):
            if account.type != AccountType.ASSET:
                continue
            balance = balances.get(account.id, Decimal("0"))
            alert = negative_balance_alert(
                account.id, account.name, balance, preference.negative_balance_threshold, today
            )
            if alert is not None:
                candidates.append(alert)

        await self._apply_candidates(user_id, candidates, preference)
        return await self._notifications.list_for_user(user_id)

    async def generate_weekly_alerts(self, user_id: uuid.UUID) -> list[Notification]:
        """Nível semanal: hábitos de consumo subindo e categorias que estouraram o orçamento."""
        preference = await self.get_preferences(user_id)
        if not preference.enabled or not preference.weekly_enabled:
            return await self._notifications.list_for_user(user_id)

        today = date.today()
        month_start = first_day_of_month(today)
        candidates: list[AlertCandidate] = []

        for habit in await self._behavior.category_habits(user_id):
            if habit.trend == TrendDirection.UP and habit.average_amount > 0:
                candidates.append(
                    spending_trend_alert(
                        habit.category_id, habit.category_name, month_start, habit.current_month_amount,
                        habit.average_amount,
                    )
                )

        summary = await self._planning.get_month_summary(user_id, month_start)
        for category_budget in summary.categories:
            if category_budget.status == BudgetStatus.OVER:
                candidates.append(
                    budget_over_alert(
                        category_budget.budget.category_id,
                        category_budget.category_name,
                        month_start,
                        category_budget.spent,
                        category_budget.budget.budgeted_amount,
                    )
                )
            # U7: o tutorial promete aviso quando o orçamento está "perto de
            # estourar" — sem isto, só existia alerta para quando já tinha
            # estourado (acima), nunca antes.
            elif category_budget.status == BudgetStatus.WARNING:
                candidates.append(
                    budget_near_alert(
                        category_budget.budget.category_id,
                        category_budget.category_name,
                        month_start,
                        category_budget.spent,
                        category_budget.budget.budgeted_amount,
                    )
                )

        await self._apply_candidates(user_id, candidates, preference)
        return await self._notifications.list_for_user(user_id)

    async def generate_monthly_alerts(self, user_id: uuid.UUID) -> list[Notification]:
        """Nível mensal: fechamento do mês anterior e metas fora do previsto."""
        preference = await self.get_preferences(user_id)
        if not preference.enabled or not preference.monthly_enabled:
            return await self._notifications.list_for_user(user_id)

        today = date.today()
        current_month_start = first_day_of_month(today)
        closed_month_start = add_months(current_month_start, -1)
        closed_month_end = current_month_start
        candidates: list[AlertCandidate] = []

        income = await self._transactions.monthly_amount(
            user_id, TransactionKind.INCOME, closed_month_start, closed_month_end
        )
        expense = await self._transactions.monthly_amount(
            user_id, TransactionKind.EXPENSE, closed_month_start, closed_month_end
        )
        if income > 0 or expense > 0:
            candidates.append(month_closed_alert(closed_month_start, income, expense, income - expense))

        for progress in await self._planning.list_goals(user_id, today):
            if (
                progress.goal.target_date is not None
                and progress.projected_completion is not None
            ):
                alert = goal_off_track_alert(
                    progress.goal.id,
                    progress.goal.name,
                    current_month_start,
                    progress.goal.target_date,
                    progress.projected_completion,
                )
                if alert is not None:
                    candidates.append(alert)

        await self._apply_candidates(user_id, candidates, preference)
        return await self._notifications.list_for_user(user_id)

    async def mark_read(self, user_id: uuid.UUID, notification_id: uuid.UUID) -> Notification:
        notification = await self._notifications.get_by_id(notification_id)
        if notification is None:
            raise NotFoundError("Notificação não encontrada.")
        if notification.user_id != user_id:
            raise ForbiddenError("Notificação não pertence ao usuário.")
        notification.is_read = True
        await self._db.flush()
        return notification
