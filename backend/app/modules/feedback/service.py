import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.feedback.domain import FeedbackRating, validate_subject
from app.modules.feedback.models import Feedback
from app.modules.feedback.repository import FeedbackRepository


class FeedbackService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._feedback = FeedbackRepository(session)

    async def submit(
        self,
        user_id: uuid.UUID,
        subject_type: str,
        subject_key: str,
        rating: FeedbackRating,
        comment: str | None = None,
    ) -> Feedback:
        subject_type, subject_key = validate_subject(subject_type, subject_key)
        feedback = Feedback(
            user_id=user_id,
            subject_type=subject_type,
            subject_key=subject_key,
            rating=rating,
            comment=comment.strip() if comment else None,
        )
        self._feedback.add(feedback)
        await self._db.flush()
        return feedback

    async def list_feedback(self, user_id: uuid.UUID) -> list[Feedback]:
        return await self._feedback.list_for_user(user_id)
