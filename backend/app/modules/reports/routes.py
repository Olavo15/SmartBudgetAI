from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import enforce_rate_limit
from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.reports.schemas import DashboardResponse, NetWorthHistoryPoint, ReportsOverviewResponse
from app.modules.reports.service import DashboardService

router = APIRouter(tags=["reports"])

# A13: mesmo com `months` limitado a no máximo 36 (acima), cada consulta de
# relatório ainda é bem mais cara que uma leitura comum — um limite por
# usuário autenticado reduz o quanto um único cliente (automatizado ou com
# bug) consegue martelar essas rotas.
_REPORTS_QUERY_MAX_ATTEMPTS = 30
_REPORTS_QUERY_WINDOW_SECONDS = 60


def get_dashboard_service(session: AsyncSession = Depends(get_db_session)) -> DashboardService:
    return DashboardService(session)


@router.get("/dashboard", response_model=DashboardResponse)
async def get_dashboard(
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(get_dashboard_service),
) -> DashboardResponse:
    return await service.build_dashboard(current_user.id)


@router.get("/reports/net-worth-history", response_model=list[NetWorthHistoryPoint])
async def get_net_worth_history(
    # A13: sem teto, `months=0`/negativo derrubava a rota com 500 (faixa de
    # datas vazia/invertida) e `months` muito grande (ex.: 30000) também
    # dava 500 — além de permitir consultas arbitrariamente caras.
    months: int = Query(6, ge=1, le=36),
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(get_dashboard_service),
) -> list[NetWorthHistoryPoint]:
    await enforce_rate_limit(
        f"reports_query:{current_user.id}", _REPORTS_QUERY_MAX_ATTEMPTS, _REPORTS_QUERY_WINDOW_SECONDS
    )
    return await service.net_worth_history(current_user.id, months)


@router.get("/reports/overview", response_model=ReportsOverviewResponse)
async def get_reports_overview(
    months: int = Query(6, ge=1, le=36),
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(get_dashboard_service),
) -> ReportsOverviewResponse:
    await enforce_rate_limit(
        f"reports_query:{current_user.id}", _REPORTS_QUERY_MAX_ATTEMPTS, _REPORTS_QUERY_WINDOW_SECONDS
    )
    return await service.monthly_overview(current_user.id, months)
