import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.modules.memory.domain import normalize_fact
from app.modules.memory.models import MemoryFact
from app.modules.memory.repository import MemoryFactRepository


class MemoryService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._facts = MemoryFactRepository(session)

    async def remember(
        self, user_id: uuid.UUID, kind: str, key: str, value: str, source: str = "user"
    ) -> MemoryFact:
        """Grava ou corrige um fato. Mesma (kind, key) atualiza o valor existente
        em vez de duplicar — é assim que uma correção é expressa."""
        kind, key, value = normalize_fact(kind, key, value)

        fact = await self._facts.get_by_kind_key(user_id, kind, key)
        if fact is None:
            fact = MemoryFact(user_id=user_id, kind=kind, key=key, value=value, source=source)
            self._facts.add(fact)
        else:
            fact.value = value
            fact.source = source

        await self._db.flush()
        return fact

    async def list_facts(self, user_id: uuid.UUID) -> list[MemoryFact]:
        return await self._facts.list_for_user(user_id)

    async def forget(self, user_id: uuid.UUID, fact_id: uuid.UUID) -> None:
        fact = await self._facts.get_by_id(fact_id)
        if fact is None:
            raise NotFoundError("Fato não encontrado.")
        if fact.user_id != user_id:
            raise ForbiddenError("Fato não pertence ao usuário.")
        await self._facts.delete(fact)
        await self._db.flush()
