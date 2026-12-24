from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.evaluation.schemas import (
    CategorizationAccuracyResponse,
    EvaluationSummaryResponse,
    FeedbackQualityResponse,
    ForecastAccuracyResponse,
)
from app.modules.evaluation.service import EvaluationService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


def get_evaluation_service(session: AsyncSession = Depends(get_db_session)) -> EvaluationService:
    return EvaluationService(session)


@router.get("/summary", response_model=EvaluationSummaryResponse)
async def evaluation_summary(
    current_user: User = Depends(get_current_user),
    service: EvaluationService = Depends(get_evaluation_service),
) -> EvaluationSummaryResponse:
    forecast = await service.forecast_accuracy(current_user.id)
    categorization = await service.categorization_accuracy(current_user.id)
    feedback = await service.feedback_quality(current_user.id)
    return EvaluationSummaryResponse(
        forecast_accuracy=[ForecastAccuracyResponse.model_validate(f, from_attributes=True) for f in forecast],
        categorization_accuracy=CategorizationAccuracyResponse.model_validate(categorization, from_attributes=True),
        feedback_quality=[FeedbackQualityResponse.model_validate(f, from_attributes=True) for f in feedback],
    )
