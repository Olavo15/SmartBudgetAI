from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.categorization.schemas import CategorySuggestionResponse
from app.modules.categorization.service import CategorizationService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(prefix="/categorization", tags=["categorization"])


def get_categorization_service(session: AsyncSession = Depends(get_db_session)) -> CategorizationService:
    return CategorizationService(session)


@router.get("/suggest", response_model=CategorySuggestionResponse | None)
async def suggest_category(
    description: str,
    current_user: User = Depends(get_current_user),
    service: CategorizationService = Depends(get_categorization_service),
) -> CategorySuggestionResponse | None:
    suggestion = await service.suggest(current_user.id, description)
    if suggestion is None:
        return None
    return CategorySuggestionResponse.model_validate(suggestion)
