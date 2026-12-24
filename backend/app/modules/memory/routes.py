import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.memory.schemas import MemoryFactCreateRequest, MemoryFactResponse
from app.modules.memory.service import MemoryService

router = APIRouter(prefix="/memory", tags=["memory"])


def get_memory_service(session: AsyncSession = Depends(get_db_session)) -> MemoryService:
    return MemoryService(session)


@router.get("/facts", response_model=list[MemoryFactResponse])
async def list_facts(
    current_user: User = Depends(get_current_user),
    service: MemoryService = Depends(get_memory_service),
) -> list[MemoryFactResponse]:
    facts = await service.list_facts(current_user.id)
    return [MemoryFactResponse.model_validate(fact) for fact in facts]


@router.post("/facts", response_model=MemoryFactResponse, status_code=201)
async def remember_fact(
    payload: MemoryFactCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: MemoryService = Depends(get_memory_service),
) -> MemoryFactResponse:
    fact = await service.remember(current_user.id, payload.kind, payload.key, payload.value)
    await db.commit()
    return MemoryFactResponse.model_validate(fact)


@router.delete("/facts/{fact_id}", status_code=204)
async def forget_fact(
    fact_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: MemoryService = Depends(get_memory_service),
) -> None:
    await service.forget(current_user.id, fact_id)
    await db.commit()
