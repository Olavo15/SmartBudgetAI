import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.feedback.models import Feedback


class FeedbackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, feedback: Feedback) -> None:
        self._session.add(feedback)

    async def list_for_user(self, user_id: uuid.UUID) -> list[Feedback]:
        result = await self._session.execute(
            select(Feedback).where(Feedback.user_id == user_id).order_by(Feedback.created_at.desc())
        )
        return list(result.scalars().all())
