from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.feedback.schemas import FeedbackCreateRequest, FeedbackResponse
from app.modules.feedback.service import FeedbackService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(prefix="/feedback", tags=["feedback"])


def get_feedback_service(session: AsyncSession = Depends(get_db_session)) -> FeedbackService:
    return FeedbackService(session)


@router.get("", response_model=list[FeedbackResponse])
async def list_feedback(
    current_user: User = Depends(get_current_user),
    service: FeedbackService = Depends(get_feedback_service),
) -> list[FeedbackResponse]:
    entries = await service.list_feedback(current_user.id)
    return [FeedbackResponse.model_validate(e) for e in entries]


@router.post("", response_model=FeedbackResponse, status_code=201)
async def submit_feedback(
    payload: FeedbackCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: FeedbackService = Depends(get_feedback_service),
) -> FeedbackResponse:
    feedback = await service.submit(
        current_user.id, payload.subject_type, payload.subject_key, payload.rating, payload.comment
    )
    await db.commit()
    return FeedbackResponse.model_validate(feedback)
