import uuid

from sqlalchemy import select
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

    async def list_for_user(self, user_id: uuid.UUID) -> list[Payment]:
        result = await self._session.execute(
            select(Payment)
            .options(selectinload(Payment.allocations))
            .where(Payment.user_id == user_id)
            .order_by(Payment.paid_on.desc())
        )
        return list(result.scalars().all())
