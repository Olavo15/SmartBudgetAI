import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.planning.domain import first_day_of_month, next_month
from app.modules.predictions.domain import ForecastPoint, moving_average_forecast
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.service import TransactionService

HISTORY_MONTHS = 6
# U5: exige pelo menos este número de meses FECHADOS e REAIS (a partir do
# primeiro lançamento do usuário) antes de calcular qualquer média — sem
# isso, meses anteriores ao início do uso do app entravam no histórico como
# "renda zero", puxando a média para baixo (ex.: um único mês de R$ 6.000
# virava previsão de R$ 1.000, dividido por 6 posições fixas).
MIN_REAL_HISTORY_MONTHS = 3


@dataclass(frozen=True)
class MonthForecast:
    horizon_month: date
    basis_months: int
    income: ForecastPoint | None
    expense: ForecastPoint | None
    projected_net_worth: ForecastPoint | None
    insufficient_history: bool


class PredictionService:
    def __init__(self, session: AsyncSession) -> None:
        self._ledger = LedgerService(session)
        self._transactions = TransactionService(session)

    async def _current_net_worth(self, user_id: uuid.UUID) -> Decimal:
        total_assets = Decimal("0")
        total_liabilities = Decimal("0")
        # A16: uma única consulta agregada para o saldo de todas as contas,
        # em vez de uma consulta de saldo por conta.
        balances = await self._ledger.get_balances(user_id)
        for account in await self._ledger.list_accounts(user_id):
            balance = balances.get(account.id, Decimal("0"))
            if account.type == AccountType.ASSET:
                total_assets += balance
            elif account.type == AccountType.LIABILITY:
                total_liabilities += balance
        return total_assets - total_liabilities

    async def forecast_next_month(self, user_id: uuid.UUID, history_months: int = HISTORY_MONTHS) -> MonthForecast:
        """Projeta o próximo mês a partir da média móvel dos últimos meses
        completos (o mês corrente é excluído por estar incompleto)."""
        today = date.today()
        current_month_start = first_day_of_month(today)
        horizon_month = next_month(current_month_start)

        # U5: nunca olha para meses ANTERIORES ao primeiro lançamento do
        # usuário — esses meses não são "renda zero", são meses em que o app
        # ainda nem existia para essa conta.
        earliest_month = await self._ledger.earliest_activity_month(user_id)

        month_starts: list[date] = []
        if earliest_month is not None:
            cursor = add_months(current_month_start, -1)
            for _ in range(history_months):
                if cursor < earliest_month:
                    break
                month_starts.append(cursor)
                cursor = add_months(cursor, -1)
            month_starts.reverse()

        if len(month_starts) < MIN_REAL_HISTORY_MONTHS:
            return MonthForecast(
                horizon_month=horizon_month,
                basis_months=len(month_starts),
                income=None,
                expense=None,
                projected_net_worth=None,
                insufficient_history=True,
            )

        income_history: list[Decimal] = []
        expense_history: list[Decimal] = []
        for month_start in month_starts:
            month_end = next_month(month_start)
            income_history.append(
                await self._transactions.monthly_amount(user_id, TransactionKind.INCOME, month_start, month_end)
            )
            expense_history.append(
                await self._transactions.monthly_amount(user_id, TransactionKind.EXPENSE, month_start, month_end)
            )

        income_forecast = moving_average_forecast(income_history)
        expense_forecast = moving_average_forecast(expense_history)

        projected_net_worth: ForecastPoint | None = None
        if income_forecast is not None and expense_forecast is not None:
            current_net_worth = await self._current_net_worth(user_id)
            projected_net_worth = ForecastPoint(
                expected=current_net_worth + income_forecast.expected - expense_forecast.expected,
                lower=current_net_worth + income_forecast.lower - expense_forecast.upper,
                upper=current_net_worth + income_forecast.upper - expense_forecast.lower,
            )

        has_activity = any(v > 0 for v in income_history + expense_history)

        return MonthForecast(
            horizon_month=horizon_month,
            basis_months=len(month_starts),
            income=income_forecast,
            expense=expense_forecast,
            projected_net_worth=projected_net_worth,
            insufficient_history=not has_activity,
        )
