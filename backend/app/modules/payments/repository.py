import uuid
from datetime import date

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.payments.models import Payment


class PaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, payment: Payment) -> None:
        self._session.add(payment)

    async def get_by_id(self, payment_id: uuid.UUID) -> Payment | None:
        result = await self._session.execute(
            select(Payment).options(selectinload(Payment.allocations)).where(Payment.id == payment_id)
        )
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, payment_id: uuid.UUID) -> Payment | None:
        """A2: trava a linha — usado por PaymentService.reverse_payment,
        para dois estornos concorrentes do mesmo pagamento não passarem os
        dois."""
        result = await self._session.execute(
            select(Payment)
            .options(selectinload(Payment.allocations))
            .where(Payment.id == payment_id)
            .with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_for_user(
        self, user_id: uuid.UUID, before: tuple[date, uuid.UUID] | None = None, limit: int | None = None
    ) -> list[Payment]:
        """D4: `before`/`limit` opcionais — paginação por keyset
        `(paid_on, id)`, não por offset (ver app/core/pagination.py para o
        raciocínio completo). `limit=None` preserva o comportamento antigo
        (lista inteira) para quem ainda precisa de todo o histórico."""
        stmt = (
            select(Payment)
            .options(selectinload(Payment.allocations))
            .where(Payment.user_id == user_id)
        )
        if before is not None:
            stmt = stmt.where(tuple_(Payment.paid_on, Payment.id) < tuple_(*before))
        stmt = stmt.order_by(Payment.paid_on.desc(), Payment.id.desc())
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())
