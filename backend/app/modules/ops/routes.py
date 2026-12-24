from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import require_admin
from app.modules.identity.models import User
from app.modules.ops.repository import SchedulerRunRepository
from app.modules.ops.schemas import SchedulerRunResponse

router = APIRouter(prefix="/ops", tags=["ops"])


@router.get("/scheduler-runs", response_model=list[SchedulerRunResponse])
async def list_scheduler_runs(
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(require_admin),
) -> list[SchedulerRunResponse]:
    """D6: visibilidade das últimas execuções de cada job do agendador
    (worker separado — ver app/workers/scheduler.py) — "alerta de falha" na
    prática: um administrador consegue ver aqui se um job não rodou no
    horário esperado ou terminou com erro, em vez de só descobrir pela
    AUSÊNCIA de um efeito (ex.: nenhuma obrigação recorrente gerada)."""
    runs = await SchedulerRunRepository(session).list_recent(limit)
    return [SchedulerRunResponse.model_validate(run) for run in runs]
