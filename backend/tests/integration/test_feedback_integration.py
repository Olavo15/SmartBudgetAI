import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.modules.feedback.domain import FeedbackRating
from app.modules.feedback.service import FeedbackService
from app.modules.identity.service import IdentityService


@pytest.mark.asyncio
async def test_submit_records_feedback(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("feedback-a@example.com", "s3nha-forte", "Teste")
    feedback = FeedbackService(db_session)

    entry = await feedback.submit(
        user.id, "forecast", "forecast:2026-12", FeedbackRating.HELPFUL, "Bateu com a realidade."
    )

    assert entry.subject_type == "forecast"
    assert entry.subject_key == "forecast:2026-12"
    assert entry.rating == FeedbackRating.HELPFUL
    assert entry.comment == "Bateu com a realidade."


@pytest.mark.asyncio
async def test_list_feedback_scoped_to_user(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user_a = await identity.register("feedback-b@example.com", "s3nha-forte", "Teste")
    user_b = await identity.register("feedback-c@example.com", "s3nha-forte", "Teste")
    feedback = FeedbackService(db_session)

    await feedback.submit(user_a.id, "highlight", "highlight:mes-vermelho", FeedbackRating.NOT_HELPFUL)
    await feedback.submit(user_b.id, "highlight", "highlight:mes-vermelho", FeedbackRating.HELPFUL)

    entries_a = await feedback.list_feedback(user_a.id)
    assert len(entries_a) == 1
    assert entries_a[0].rating == FeedbackRating.NOT_HELPFUL


@pytest.mark.asyncio
async def test_submit_rejects_empty_subject_key(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("feedback-d@example.com", "s3nha-forte", "Teste")
    feedback = FeedbackService(db_session)

    with pytest.raises(ValidationAppError):
        await feedback.submit(user.id, "highlight", "   ", FeedbackRating.HELPFUL)
