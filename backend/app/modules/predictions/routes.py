from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.evaluation.service import EvaluationService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.predictions.schemas import MonthForecastResponse
from app.modules.predictions.service import PredictionService

router = APIRouter(prefix="/predictions", tags=["predictions"])


def get_prediction_service(session: AsyncSession = Depends(get_db_session)) -> PredictionService:
    return PredictionService(session)


def get_evaluation_service(session: AsyncSession = Depends(get_db_session)) -> EvaluationService:
    return EvaluationService(session)


@router.get("/forecast", response_model=MonthForecastResponse)
async def forecast_next_month(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PredictionService = Depends(get_prediction_service),
    evaluation: EvaluationService = Depends(get_evaluation_service),
) -> MonthForecastResponse:
    forecast = await service.forecast_next_month(current_user.id)
    await evaluation.snapshot_forecast_if_needed(current_user.id)
    await db.commit()
    return MonthForecastResponse.model_validate(forecast, from_attributes=True)
