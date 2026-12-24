import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.service import LedgerService
from app.modules.behavior.domain import (
    CategoryHabit,
    RecurringPattern,
    TransactionPoint,
    classify_trend,
    detect_recurring_patterns,
)
from app.modules.planning.domain import first_day_of_month, next_month
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


class BehaviorService:
    def __init__(self, session: AsyncSession) -> None:
        self._transactions = TransactionService(session)
        self._ledger = LedgerService(session)

    async def detect_recurring_expenses(self, user_id: uuid.UUID, months: int = 6) -> list[RecurringPattern]:
        today = date.today()
        start = add_months(first_day_of_month(today), -(months - 1))

        details = await self._transactions.list_transactions_detailed(user_id)
        points = [
            TransactionPoint(
                description=d.description,
                category_name=d.category_name,
                amount=d.amount,
                occurred_on=d.occurred_on,
            )
            for d in details
            if d.transaction.kind == TransactionKind.EXPENSE and d.occurred_on >= start
        ]
        return detect_recurring_patterns(points)

    async def category_habits(self, user_id: uuid.UUID, months: int = 6) -> list[CategoryHabit]:
        today = date.today()
        current_month_start = first_day_of_month(today)

        # U5: não inclui meses anteriores ao primeiro lançamento do usuário
        # no histórico — sem este corte, esses meses entravam como "gasto
        # zero" na média, puxando-a artificialmente para baixo (mesma
        # distorção de PredictionService.forecast_next_month).
        earliest_month = await self._ledger.earliest_activity_month(user_id)

        month_starts: list[date] = []
        cursor = current_month_start
        for _ in range(months):
            if earliest_month is not None and cursor < earliest_month:
                break
            month_starts.append(cursor)
            cursor = add_months(cursor, -1)
        month_starts.reverse()

        if not month_starts:
            return []

        # A16: uma única consulta agregada por (mês, categoria) para todo o
        # período, em vez de uma consulta por categoria POR mês (antes:
        # categorias × 6 meses).
        totals = await self._transactions.monthly_amounts_by_month_and_category(
            user_id, TransactionKind.EXPENSE, month_starts[0], next_month(month_starts[-1])
        )

        habits: list[CategoryHabit] = []
        for category in await self._transactions.list_categories(user_id):
            if category.kind != CategoryKind.EXPENSE:
                continue

            amounts = [totals.get((month_start, category.id), Decimal("0")) for month_start in month_starts]

            current_month_amount = amounts[-1]
            previous_amounts = amounts[:-1]
            if current_month_amount <= 0 and not any(previous_amounts):
                continue

            habits.append(
                CategoryHabit(
                    category_id=category.id,
                    category_name=category.name,
                    average_amount=(
                        sum(previous_amounts, Decimal("0")) / len(previous_amounts)
                        if previous_amounts
                        else Decimal("0")
                    ),
                    current_month_amount=current_month_amount,
                    trend=classify_trend(current_month_amount, previous_amounts),
                )
            )

        habits.sort(key=lambda h: h.current_month_amount, reverse=True)
        return habits
