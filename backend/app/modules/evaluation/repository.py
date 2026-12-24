import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.evaluation.models import CategorizationFeedback, ForecastSnapshot


class ForecastSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create(
        self,
        user_id: uuid.UUID,
        horizon_month: date,
        basis_months: int,
        predicted_income: Decimal | None,
        predicted_expense: Decimal | None,
        predicted_net_worth: Decimal | None,
    ) -> ForecastSnapshot:
        """Upsert atômico (mesma técnica usada para corrigir a corrida em
        NotificationPreference): se já existe um snapshot para este
        usuário+mês, mantém o que foi gravado primeiro — é intencionalmente
        imutável, para servir de baseline estável."""
        stmt = (
            pg_insert(ForecastSnapshot)
            .values(
                user_id=user_id,
                horizon_month=horizon_month,
                basis_months=basis_months,
                predicted_income=predicted_income,
                predicted_expense=predicted_expense,
                predicted_net_worth=predicted_net_worth,
            )
            .on_conflict_do_nothing(index_elements=["user_id", "horizon_month"])
        )
        await self._session.execute(stmt)
        result = await self._session.execute(
            select(ForecastSnapshot).where(
                ForecastSnapshot.user_id == user_id, ForecastSnapshot.horizon_month == horizon_month
            )
        )
        return result.scalar_one()

    async def list_for_user(self, user_id: uuid.UUID, limit: int) -> list[ForecastSnapshot]:
        result = await self._session.execute(
            select(ForecastSnapshot)
            .where(ForecastSnapshot.user_id == user_id)
            .order_by(ForecastSnapshot.horizon_month.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


class CategorizationFeedbackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, feedback: CategorizationFeedback) -> None:
        self._session.add(feedback)

    async def summary_for_user(self, user_id: uuid.UUID) -> tuple[int, int]:
        """Retorna (avaliados, acertos) considerando só os casos em que havia
        sugestão (sem sugestão não há o que avaliar)."""
        result = await self._session.execute(
            select(CategorizationFeedback).where(
                CategorizationFeedback.user_id == user_id, CategorizationFeedback.had_suggestion.is_(True)
            )
        )
        rows = list(result.scalars().all())
        matched = sum(1 for r in rows if r.matched)
        return len(rows), matched
