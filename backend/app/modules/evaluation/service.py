import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.categorization.service import CategorizationService
from app.modules.evaluation.domain import (
    CategorizationAccuracy,
    FeedbackQuality,
    ForecastAccuracy,
    absolute_percentage_error,
)
from app.modules.evaluation.models import CategorizationFeedback, ForecastSnapshot
from app.modules.evaluation.repository import CategorizationFeedbackRepository, ForecastSnapshotRepository
from app.modules.feedback.domain import FeedbackRating
from app.modules.feedback.repository import FeedbackRepository
from app.modules.planning.domain import first_day_of_month, next_month
from app.modules.predictions.service import PredictionService
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.service import TransactionService


class EvaluationService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._snapshots = ForecastSnapshotRepository(session)
        self._categorization_feedback = CategorizationFeedbackRepository(session)
        self._feedback = FeedbackRepository(session)
        self._predictions = PredictionService(session)
        self._categorization = CategorizationService(session)
        self._ledger = LedgerService(session)
        self._transactions = TransactionService(session)

    async def snapshot_forecast_if_needed(self, user_id: uuid.UUID) -> None:
        forecast = await self._predictions.forecast_next_month(user_id)
        await self._snapshots.get_or_create(
            user_id=user_id,
            horizon_month=forecast.horizon_month,
            basis_months=forecast.basis_months,
            predicted_income=forecast.income.expected if forecast.income else None,
            predicted_expense=forecast.expense.expected if forecast.expense else None,
            predicted_net_worth=forecast.projected_net_worth.expected if forecast.projected_net_worth else None,
        )
        await self._db.flush()

    async def list_forecast_snapshots(self, user_id: uuid.UUID, limit: int = 12) -> list[ForecastSnapshot]:
        return await self._snapshots.list_for_user(user_id, limit)

    async def record_categorization_outcome(
        self, user_id: uuid.UUID, description: str, chosen_category_id: uuid.UUID
    ) -> None:
        """Deve ser chamado ANTES de CategorizationService.learn para esta
        mesma transação — avalia o modelo no estado em que estava, sem o
        viés de já ter aprendido com o exemplo que está sendo avaliado."""
        suggestion = await self._categorization.suggest(user_id, description)
        self._categorization_feedback.add(
            CategorizationFeedback(
                user_id=user_id,
                had_suggestion=suggestion is not None,
                matched=(suggestion.category_id == chosen_category_id) if suggestion is not None else None,
            )
        )
        await self._db.flush()

    async def _net_worth_as_of(self, user_id: uuid.UUID, as_of) -> Decimal:
        total_assets = Decimal("0")
        total_liabilities = Decimal("0")
        for account in await self._ledger.list_accounts(user_id):
            balance = await self._ledger.get_balance_as_of(user_id, account.id, as_of)
            if account.type == AccountType.ASSET:
                total_assets += balance
            elif account.type == AccountType.LIABILITY:
                total_liabilities += balance
        return total_assets - total_liabilities

    async def forecast_accuracy(self, user_id: uuid.UUID, limit: int = 12) -> list[ForecastAccuracy]:
        current_month_start = first_day_of_month(date.today())
        results: list[ForecastAccuracy] = []

        for snapshot in await self._snapshots.list_for_user(user_id, limit):
            if snapshot.horizon_month >= current_month_start:
                continue  # o mês previsto ainda não fechou; não dá pra avaliar ainda

            month_end = next_month(snapshot.horizon_month)
            actual_income = await self._transactions.monthly_amount(
                user_id, TransactionKind.INCOME, snapshot.horizon_month, month_end
            )
            actual_expense = await self._transactions.monthly_amount(
                user_id, TransactionKind.EXPENSE, snapshot.horizon_month, month_end
            )
            actual_net_worth = await self._net_worth_as_of(user_id, month_end - timedelta(days=1))

            results.append(
                ForecastAccuracy(
                    horizon_month=snapshot.horizon_month,
                    predicted_income=snapshot.predicted_income,
                    actual_income=actual_income,
                    income_error_pct=(
                        absolute_percentage_error(snapshot.predicted_income, actual_income)
                        if snapshot.predicted_income is not None
                        else None
                    ),
                    predicted_expense=snapshot.predicted_expense,
                    actual_expense=actual_expense,
                    expense_error_pct=(
                        absolute_percentage_error(snapshot.predicted_expense, actual_expense)
                        if snapshot.predicted_expense is not None
                        else None
                    ),
                    predicted_net_worth=snapshot.predicted_net_worth,
                    actual_net_worth=actual_net_worth,
                    net_worth_error_pct=(
                        absolute_percentage_error(snapshot.predicted_net_worth, actual_net_worth)
                        if snapshot.predicted_net_worth is not None
                        else None
                    ),
                )
            )

        results.sort(key=lambda r: r.horizon_month)
        return results

    async def categorization_accuracy(self, user_id: uuid.UUID) -> CategorizationAccuracy:
        evaluated, matched = await self._categorization_feedback.summary_for_user(user_id)
        accuracy_pct = (
            (Decimal(matched) / Decimal(evaluated) * 100).quantize(Decimal("0.01")) if evaluated > 0 else None
        )
        return CategorizationAccuracy(evaluated_count=evaluated, matched_count=matched, accuracy_pct=accuracy_pct)

    async def feedback_quality(self, user_id: uuid.UUID) -> list[FeedbackQuality]:
        entries = await self._feedback.list_for_user(user_id)
        by_subject: dict[str, list[FeedbackRating]] = defaultdict(list)
        for entry in entries:
            by_subject[entry.subject_type].append(entry.rating)

        results: list[FeedbackQuality] = []
        for subject_type, ratings in sorted(by_subject.items()):
            helpful = sum(1 for r in ratings if r == FeedbackRating.HELPFUL)
            not_helpful = sum(1 for r in ratings if r == FeedbackRating.NOT_HELPFUL)
            total = helpful + not_helpful
            results.append(
                FeedbackQuality(
                    subject_type=subject_type,
                    helpful_count=helpful,
                    not_helpful_count=not_helpful,
                    helpful_ratio_pct=(
                        (Decimal(helpful) / Decimal(total) * 100).quantize(Decimal("0.01")) if total > 0 else None
                    ),
                )
            )
        return results
