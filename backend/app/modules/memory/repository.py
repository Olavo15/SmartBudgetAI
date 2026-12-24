import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.memory.models import MemoryFact


class MemoryFactRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, fact: MemoryFact) -> None:
        self._session.add(fact)

    async def get_by_id(self, fact_id: uuid.UUID) -> MemoryFact | None:
        result = await self._session.execute(select(MemoryFact).where(MemoryFact.id == fact_id))
        return result.scalar_one_or_none()

    async def get_by_kind_key(self, user_id: uuid.UUID, kind: str, key: str) -> MemoryFact | None:
        result = await self._session.execute(
            select(MemoryFact).where(
                MemoryFact.user_id == user_id, MemoryFact.kind == kind, MemoryFact.key == key
            )
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[MemoryFact]:
        result = await self._session.execute(
            select(MemoryFact).where(MemoryFact.user_id == user_id).order_by(MemoryFact.updated_at.desc())
        )
        return list(result.scalars().all())

    async def delete(self, fact: MemoryFact) -> None:
        await self._session.delete(fact)
