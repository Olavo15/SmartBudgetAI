import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.cards.service import CardService
from app.modules.debts.domain import InstallmentStatus as DebtInstallmentStatus
from app.modules.debts.service import DebtService
from app.modules.obligations.domain import ObligationStatus, effective_status
from app.modules.obligations.service import ObligationService
from app.modules.planning.domain import BudgetStatus, first_day_of_month, next_month
from app.modules.planning.service import PlanningService
from app.modules.reports.domain import month_label
from app.modules.reports.schemas import (
    CashflowWeek,
    CategorySpend,
    DashboardResponse,
    Highlight,
    MonthlyTotals,
    NetWorthByType,
    NetWorthHistoryPoint,
    OpenInvoicesSummary,
    ReportsOverviewResponse,
    UpcomingItem,
)
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService

CASHFLOW_WEEKS = 6
# A16: horizonte "sem limite" para pegar TODA fatura em aberto (não só as
# que vencem em breve) numa única consulta agregada — ver
# DashboardService._open_invoices_summary.
_DATE_FAR_FUTURE = date(9999, 12, 31)


class DashboardService:
    def __init__(self, session: AsyncSession) -> None:
        self._ledger = LedgerService(session)
        self._obligations = ObligationService(session)
        self._debts = DebtService(session)
        self._cards = CardService(session)
        self._transactions = TransactionService(session)
        self._planning = PlanningService(session)

    async def _net_worth(self, user_id: uuid.UUID) -> NetWorthByType:
        # A15: "de hoje" precisa parar em hoje — sem o corte de data, 12
        # meses de aluguel cadastrados de uma vez (ou uma dívida antiga)
        # descontavam o valor inteiro do patrimônio líquido ATUAL, que
        # passava a divergir de net_worth_history (já filtrado por data).
        accounts = await self._ledger.list_accounts(user_id)
        balances = await self._ledger.get_balances_as_of(user_id, date.today())
        total_assets = Decimal("0")
        total_liabilities = Decimal("0")
        for account in accounts:
            balance = balances.get(account.id, Decimal("0"))
            if account.type == AccountType.ASSET:
                total_assets += balance
            elif account.type == AccountType.LIABILITY:
                total_liabilities += balance

        return NetWorthByType(
            asset=total_assets, liability=total_liabilities, net_worth=total_assets - total_liabilities
        )

    async def _month_totals(self, user_id: uuid.UUID, today: date) -> tuple[Decimal, Decimal]:
        month_start = first_day_of_month(today)
        month_end = next_month(month_start)
        income = await self._transactions.monthly_amount(user_id, TransactionKind.INCOME, month_start, month_end)
        expense = await self._transactions.monthly_amount(
            user_id, TransactionKind.EXPENSE, month_start, month_end
        )
        return income, expense

    async def _upcoming_obligations(self, user_id: uuid.UUID, today: date, horizon: date) -> list[UpcomingItem]:
        items: list[UpcomingItem] = []
        for obligation in await self._obligations.list_obligations(user_id):
            status = effective_status(obligation.status, obligation.due_date, today)
            if status not in (ObligationStatus.PENDING, ObligationStatus.OVERDUE):
                continue
            if obligation.due_date > horizon:
                continue
            items.append(
                UpcomingItem(
                    kind="obligation",
                    id=obligation.id,
                    name=obligation.name,
                    amount=obligation.amount,
                    due_date=obligation.due_date,
                    is_overdue=status == ObligationStatus.OVERDUE,
                )
            )
        return items

    async def _upcoming_debt_installments(
        self, user_id: uuid.UUID, today: date, horizon: date
    ) -> list[UpcomingItem]:
        items: list[UpcomingItem] = []
        for installment, debt_name in await self._debts.list_pending_installments_due_by(user_id, horizon):
            items.append(
                UpcomingItem(
                    kind="debt_installment",
                    id=installment.id,
                    name=f"{debt_name} ({installment.installment_number})",
                    amount=installment.principal_component + installment.interest_component,
                    due_date=installment.due_date,
                    is_overdue=installment.due_date < today,
                )
            )
        return items

    async def _upcoming_invoices(self, user_id: uuid.UUID, today: date, horizon: date) -> list[UpcomingItem]:
        items: list[UpcomingItem] = []
        for invoice, card_name, outstanding in await self._cards.list_pending_invoices_due_by(user_id, horizon):
            if outstanding <= 0:
                continue
            items.append(
                UpcomingItem(
                    kind="invoice",
                    id=invoice.id,
                    name=f"Fatura {card_name}",
                    amount=outstanding,
                    due_date=invoice.due_date,
                    is_overdue=invoice.due_date < today,
                )
            )
        return items

    async def _open_invoices_summary(self, user_id: uuid.UUID) -> OpenInvoicesSummary:
        # A16: antes, uma consulta por cartão (`list_cards`) e, para CADA
        # cartão, uma consulta por fatura (`list_invoices`) e, para CADA
        # fatura, mais duas (`invoice_outstanding_amount` busca a fatura E
        # as parcelas) — "cartões × faturas × 3" consultas. `_DATE_FAR_FUTURE`
        # como horizonte faz `list_pending_invoices_due_by` (já usada por
        # Notifications/Upcoming) devolver TODAS as faturas em aberto com
        # saldo, já agregadas, numa única consulta.
        total = Decimal("0")
        totals_by_card: dict[uuid.UUID, Decimal] = {}
        next_due: date | None = None

        for invoice, _card_name, outstanding in await self._cards.list_pending_invoices_due_by(
            user_id, _DATE_FAR_FUTURE
        ):
            if outstanding <= 0:
                continue
            totals_by_card[invoice.card_id] = totals_by_card.get(invoice.card_id, Decimal("0")) + outstanding
            total += outstanding
            if next_due is None or invoice.due_date < next_due:
                next_due = invoice.due_date
        card_count = len(totals_by_card)

        return OpenInvoicesSummary(total=total, card_count=card_count, next_due_date=next_due)

    def _bucket_by_week(self, items: list[UpcomingItem], today: date) -> list[CashflowWeek]:
        # U9: itens com vencimento no passado (`week_index` negativo) eram
        # descartados da série semanal — a dívida existia (o alerta de
        # atraso aparecia em "Próximos vencimentos"), mas o valor sumia do
        # gráfico de saídas previstas, como se já tivesse sido paga ou nunca
        # existido. Agora entram numa coluna própria "Atrasado", na frente
        # das semanas futuras.
        overdue_total = Decimal("0")
        buckets = [Decimal("0") for _ in range(CASHFLOW_WEEKS)]
        for item in items:
            week_index = (item.due_date - today).days // 7
            if week_index < 0:
                overdue_total += item.amount
            elif week_index < CASHFLOW_WEEKS:
                buckets[week_index] += item.amount

        weeks = [CashflowWeek(week_label="Atrasado", start_date=today, amount=overdue_total)]
        weeks.extend(
            CashflowWeek(
                week_label=f"S{i + 1}",
                start_date=today + timedelta(days=i * 7),
                amount=buckets[i],
            )
            for i in range(CASHFLOW_WEEKS)
        )
        return weeks

    async def build_dashboard(self, user_id: uuid.UUID, horizon_days: int = 30) -> DashboardResponse:
        today = date.today()
        horizon = today + timedelta(days=horizon_days)
        cashflow_horizon = today + timedelta(days=CASHFLOW_WEEKS * 7)

        net_worth = await self._net_worth(user_id)
        month_income, month_expense = await self._month_totals(user_id, today)
        open_invoices = await self._open_invoices_summary(user_id)

        all_upcoming = [
            *await self._upcoming_obligations(user_id, today, cashflow_horizon),
            *await self._upcoming_debt_installments(user_id, today, cashflow_horizon),
            *await self._upcoming_invoices(user_id, today, cashflow_horizon),
        ]
        cashflow_weeks = self._bucket_by_week(all_upcoming, today)

        upcoming = [item for item in all_upcoming if item.due_date <= horizon]
        upcoming.sort(key=lambda item: item.due_date)
        overdue_count = sum(1 for item in upcoming if item.is_overdue)

        return DashboardResponse(
            net_worth=net_worth,
            month_income=month_income,
            month_expense=month_expense,
            open_invoices=open_invoices,
            cashflow_weeks=cashflow_weeks,
            upcoming=upcoming,
            overdue_count=overdue_count,
        )

    async def net_worth_history(self, user_id: uuid.UUID, months: int = 6) -> list[NetWorthHistoryPoint]:
        """Patrimônio ao final de cada um dos últimos 'months' meses, calculado a
        partir do razão contábil (sem depender de snapshots armazenados)."""
        accounts = await self._ledger.list_accounts(user_id)
        today = date.today()

        month_starts = []
        cursor = first_day_of_month(today)
        for _ in range(months):
            month_starts.append(cursor)
            cursor = add_months(cursor, -1)
        month_starts.reverse()

        points: list[NetWorthHistoryPoint] = []
        for month_start in month_starts:
            as_of = next_month(month_start) - timedelta(days=1)
            # A16: uma consulta agregada por mês (todas as contas de uma
            # vez) em vez de uma consulta por conta por mês.
            balances = await self._ledger.get_balances_as_of(user_id, as_of)
            total_assets = Decimal("0")
            total_liabilities = Decimal("0")
            for account in accounts:
                balance = balances.get(account.id, Decimal("0"))
                if account.type == AccountType.ASSET:
                    total_assets += balance
                elif account.type == AccountType.LIABILITY:
                    total_liabilities += balance
            points.append(
                NetWorthHistoryPoint(
                    month=month_start,
                    asset=total_assets,
                    liability=total_liabilities,
                    net_worth=total_assets - total_liabilities,
                )
            )
        return points

    async def _sum_interest_paid(self, user_id: uuid.UUID, start: date, end: date) -> Decimal:
        total = Decimal("0")
        for debt in await self._debts.list_debts(user_id):
            for installment in await self._debts.list_installments(user_id, debt.id):
                if installment.status == DebtInstallmentStatus.PAID and start <= installment.due_date < end:
                    total += installment.interest_component
        return total

    async def monthly_overview(self, user_id: uuid.UUID, months: int = 6) -> ReportsOverviewResponse:
        """Estatísticas descritivas reais do período: nenhum dos destaques aqui
        é gerado por IA — são comparações determinísticas sobre dados já existentes."""
        today = date.today()
        month_starts = []
        cursor = first_day_of_month(today)
        for _ in range(months):
            month_starts.append(cursor)
            cursor = add_months(cursor, -1)
        month_starts.reverse()

        monthly_totals: list[MonthlyTotals] = []
        for month_start in month_starts:
            month_end = next_month(month_start)
            income = await self._transactions.monthly_amount(
                user_id, TransactionKind.INCOME, month_start, month_end
            )
            expense = await self._transactions.monthly_amount(
                user_id, TransactionKind.EXPENSE, month_start, month_end
            )
            monthly_totals.append(
                MonthlyTotals(month=month_start, income=income, expense=expense, surplus=income - expense)
            )

        current_month_start = month_starts[-1]
        current_month_end = next_month(current_month_start)

        # A16: uma única consulta agregada por categoria em vez de uma
        # consulta por categoria do usuário.
        category_totals = await self._transactions.monthly_amounts_by_category(
            user_id, TransactionKind.EXPENSE, current_month_start, current_month_end
        )
        category_breakdown: list[CategorySpend] = []
        for category in await self._transactions.list_categories(user_id):
            if category.kind != CategoryKind.EXPENSE:
                continue
            amount = category_totals.get(category.id, Decimal("0"))
            if amount > 0:
                category_breakdown.append(CategorySpend(category=category.name, amount=amount))
        # BL-06: "Sem categoria" — compra de cartão, obrigação ou
        # transação lançados sem escolher uma categoria. Sem esta linha, a
        # soma do detalhamento por categoria nunca fechava com "Despesas
        # do mês" (ver _month_totals) sempre que houvesse gasto não
        # categorizado.
        uncategorized = category_totals.get(None, Decimal("0"))
        if uncategorized > 0:
            category_breakdown.append(CategorySpend(category="Sem categoria", amount=uncategorized))
        category_breakdown.sort(key=lambda c: c.amount, reverse=True)

        highlights: list[Highlight] = []

        # U6: o mês corrente (`monthly_totals[-1]`) está sempre incompleto —
        # compará-lo com a média dos meses anteriores dizia "teve o menor
        # gasto do período" sempre que ele estivesse 1% abaixo da média, o
        # que é quase sempre verdade para um mês ainda em andamento, MESMO
        # quando ele não é, de fato, o de menor gasto. Em vez de comparar
        # com uma média, identifica o mês FECHADO de menor e de maior gasto
        # e só destaca os dois quando houver pelo menos 2 meses fechados
        # para comparar.
        closed_totals = monthly_totals[:-1]
        if len(closed_totals) >= 2:
            lowest = min(closed_totals, key=lambda m: m.expense)
            highest = max(closed_totals, key=lambda m: m.expense)
            if lowest.month != highest.month:
                highlights.append(
                    Highlight(
                        title=f"{month_label(lowest.month)} teve o menor gasto do período",
                        detail=f"R$ {lowest.expense}, entre os meses já fechados.",
                        tone="positive",
                    )
                )
                highlights.append(
                    Highlight(
                        title=f"{month_label(highest.month)} teve o maior gasto do período",
                        detail=f"R$ {highest.expense}, entre os meses já fechados.",
                        tone="warning",
                    )
                )

        # U6: também só entre meses fechados — o mês corrente pode estar
        # "no vermelho" simplesmente porque a receita do mês (ex.: salário)
        # ainda não entrou, não porque o mês de fato terminou deficitário.
        red_months = [m for m in closed_totals if m.surplus < 0]
        if red_months:
            worst = min(red_months, key=lambda m: m.surplus)
            label = "o único mês no vermelho" if len(red_months) == 1 else "o pior mês do período"
            highlights.append(
                Highlight(
                    title=f"{month_label(worst.month)} foi {label}",
                    detail=f"Despesas superaram receitas em R$ {abs(worst.surplus)}.",
                    tone="negative",
                )
            )

        interest_paid = await self._sum_interest_paid(user_id, month_starts[0], current_month_end)
        if interest_paid > 0:
            highlights.append(
                Highlight(
                    title=f"Juros pagos: R$ {interest_paid} no período",
                    detail="Soma das parcelas de dívidas e financiamentos já pagas no período.",
                    tone="neutral",
                )
            )

        current_summary = await self._planning.get_month_summary(user_id, current_month_start)
        over_budget = [c for c in current_summary.categories if c.status == BudgetStatus.OVER]
        if over_budget:
            worst_category = max(
                over_budget,
                key=lambda c: (c.spent / c.budget.budgeted_amount) if c.budget.budgeted_amount else Decimal("0"),
            )
            pct = (
                (worst_category.spent / worst_category.budget.budgeted_amount * 100)
                if worst_category.budget.budgeted_amount
                else Decimal("0")
            )
            highlights.append(
                Highlight(
                    title=f"{worst_category.category_name} passou do orçamento",
                    detail=f"R$ {worst_category.spent} de R$ {worst_category.budget.budgeted_amount} ({pct:.0f}%).",
                    tone="warning",
                )
            )

        return ReportsOverviewResponse(
            months=monthly_totals, category_breakdown=category_breakdown, highlights=highlights
        )
