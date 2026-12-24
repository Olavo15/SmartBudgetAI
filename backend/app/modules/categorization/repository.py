import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.categorization.models import CategorizationModel


class CategorizationModelRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, model: CategorizationModel) -> None:
        self._session.add(model)

    async def get_by_user(self, user_id: uuid.UUID) -> CategorizationModel | None:
        result = await self._session.execute(
            select(CategorizationModel).where(CategorizationModel.user_id == user_id)
        )
        return result.scalar_one_or_none()
