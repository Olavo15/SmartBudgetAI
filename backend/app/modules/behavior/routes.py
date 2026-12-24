from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import enforce_rate_limit
from app.database.session import get_db_session
from app.modules.behavior.schemas import CategoryHabitResponse, RecurringPatternResponse
from app.modules.behavior.service import BehaviorService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(prefix="/behavior", tags=["behavior"])

# A13: mesmo raciocínio de app/modules/reports/routes.py.
_REPORTS_QUERY_MAX_ATTEMPTS = 30
_REPORTS_QUERY_WINDOW_SECONDS = 60


def get_behavior_service(session: AsyncSession = Depends(get_db_session)) -> BehaviorService:
    return BehaviorService(session)


@router.get("/recurring-patterns", response_model=list[RecurringPatternResponse])
async def recurring_patterns(
    # A13: mesmo teto de app/modules/reports/routes.py — sem ele, `months=0`
    # ou negativo derruba a rota com 500, e valores muito grandes permitem
    # consultas arbitrariamente caras.
    months: int = Query(6, ge=1, le=36),
    current_user: User = Depends(get_current_user),
    service: BehaviorService = Depends(get_behavior_service),
) -> list[RecurringPatternResponse]:
    await enforce_rate_limit(
        f"reports_query:{current_user.id}", _REPORTS_QUERY_MAX_ATTEMPTS, _REPORTS_QUERY_WINDOW_SECONDS
    )
    patterns = await service.detect_recurring_expenses(current_user.id, months)
    return [RecurringPatternResponse.model_validate(p, from_attributes=True) for p in patterns]


@router.get("/category-habits", response_model=list[CategoryHabitResponse])
async def category_habits(
    months: int = Query(6, ge=1, le=36),
    current_user: User = Depends(get_current_user),
    service: BehaviorService = Depends(get_behavior_service),
) -> list[CategoryHabitResponse]:
    await enforce_rate_limit(
        f"reports_query:{current_user.id}", _REPORTS_QUERY_MAX_ATTEMPTS, _REPORTS_QUERY_WINDOW_SECONDS
    )
    habits = await service.category_habits(current_user.id, months)
    return [CategoryHabitResponse.model_validate(h, from_attributes=True) for h in habits]
