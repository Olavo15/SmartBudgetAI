from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user, require_admin
from app.modules.identity.models import User
from app.modules.knowledge.schemas import EconomicIndicatorResponse, KnowledgeSearchResultResponse
from app.modules.knowledge.service import KnowledgeService

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def get_knowledge_service(session: AsyncSession = Depends(get_db_session)) -> KnowledgeService:
    return KnowledgeService(session)


@router.get("/indicators", response_model=list[EconomicIndicatorResponse])
async def latest_indicators(
    current_user: User = Depends(get_current_user),
    service: KnowledgeService = Depends(get_knowledge_service),
) -> list[EconomicIndicatorResponse]:
    points = await service.latest_indicators()
    return [EconomicIndicatorResponse.model_validate(p) for p in points]


@router.post("/indicators/refresh", response_model=list[EconomicIndicatorResponse])
async def refresh_indicators(
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(require_admin),
    service: KnowledgeService = Depends(get_knowledge_service),
) -> list[EconomicIndicatorResponse]:
    points = await service.refresh_indicators()
    await db.commit()
    return [EconomicIndicatorResponse.model_validate(p) for p in points]


@router.get("/search", response_model=list[KnowledgeSearchResultResponse])
async def search_knowledge(
    q: str,
    current_user: User = Depends(get_current_user),
    service: KnowledgeService = Depends(get_knowledge_service),
) -> list[KnowledgeSearchResultResponse]:
    results = await service.search(q)
    return [KnowledgeSearchResultResponse.model_validate(r, from_attributes=True) for r in results]
