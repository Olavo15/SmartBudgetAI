import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.planning.schemas import (
    BudgetSetRequest,
    ContributionCreateRequest,
    GoalCreateRequest,
    GoalResponse,
    MonthSummaryResponse,
)
from app.modules.planning.service import GoalProgress, MonthSummary, PlanningService

router = APIRouter(prefix="/planning", tags=["planning"])


def get_planning_service(session: AsyncSession = Depends(get_db_session)) -> PlanningService:
    return PlanningService(session)


def _summary_response(summary: MonthSummary) -> MonthSummaryResponse:
    available = summary.budgeted_total - summary.spent_total
    percent_used = (
        (summary.spent_total / summary.budgeted_total * 100) if summary.budgeted_total > 0 else Decimal("0")
    ).quantize(Decimal("0.01"))
    return MonthSummaryResponse(
        month=summary.month,
        budgeted_total=summary.budgeted_total,
        spent_total=summary.spent_total,
        available=available,
        percent_used=percent_used,
        uncategorized_spent=summary.uncategorized_spent,
        categories=[
            {
                "budget_id": c.budget.id,
                "category_id": c.budget.category_id,
                "category_name": c.category_name,
                "budgeted_amount": c.budget.budgeted_amount,
                "spent": c.spent,
                "status": c.status,
            }
            for c in summary.categories
        ],
    )


def _goal_response(progress: GoalProgress) -> GoalResponse:
    return GoalResponse(
        id=progress.goal.id,
        name=progress.goal.name,
        target_amount=progress.goal.target_amount,
        current_amount=progress.goal.current_amount,
        target_date=progress.goal.target_date,
        projected_completion=progress.projected_completion,
    )


@router.post("/budgets", response_model=MonthSummaryResponse, status_code=201)
async def set_budget(
    payload: BudgetSetRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> MonthSummaryResponse:
    await service.set_budget(current_user.id, payload.category_id, payload.month, payload.budgeted_amount)
    summary = await service.get_month_summary(current_user.id, payload.month)
    await db.commit()
    return _summary_response(summary)


@router.delete("/budgets/{budget_id}", status_code=204)
async def delete_budget(
    budget_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> None:
    await service.delete_budget(current_user.id, budget_id)
    await db.commit()


@router.get("/summary", response_model=MonthSummaryResponse)
async def get_summary(
    month: date,
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> MonthSummaryResponse:
    summary = await service.get_month_summary(current_user.id, month)
    return _summary_response(summary)


@router.get("/goals", response_model=list[GoalResponse])
async def list_goals(
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> list[GoalResponse]:
    progress = await service.list_goals(current_user.id, date.today())
    return [_goal_response(p) for p in progress]


@router.post("/goals", response_model=GoalResponse, status_code=201)
async def create_goal(
    payload: GoalCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> GoalResponse:
    goal = await service.create_goal(current_user.id, payload.name, payload.target_amount, payload.target_date)
    await db.commit()
    return _goal_response(GoalProgress(goal=goal, projected_completion=None))


@router.delete("/goals/{goal_id}", status_code=204)
async def delete_goal(
    goal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> None:
    await service.delete_goal(current_user.id, goal_id)
    await db.commit()


@router.delete("/goals/{goal_id}/contributions/latest", response_model=GoalResponse)
async def undo_last_contribution(
    goal_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> GoalResponse:
    goal = await service.undo_last_contribution(current_user.id, goal_id)
    progress = await service.list_goals(current_user.id, date.today())
    updated = next((p for p in progress if p.goal.id == goal.id), GoalProgress(goal=goal, projected_completion=None))
    await db.commit()
    return _goal_response(updated)


@router.post("/goals/{goal_id}/contributions", response_model=GoalResponse, status_code=201)
async def add_contribution(
    goal_id: uuid.UUID,
    payload: ContributionCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PlanningService = Depends(get_planning_service),
) -> GoalResponse:
    await service.add_contribution(current_user.id, goal_id, payload.amount, payload.contributed_on)
    # Buscar o progresso ANTES do commit: `set_rls_user` usa `SET LOCAL`,
    # que só vale até o fim da transação atual (ver app/core/rls_context.py).
    # Consultar depois do commit faz a sessão abrir uma transação nova sem
    # `app.current_user_id` definido — RLS nega tudo por padrão, a lista
    # vem vazia, `next(...)` estoura `StopIteration` (vira 500), e o aporte
    # já foi salvo: o usuário vê erro, tenta de novo e duplica o valor.
    progress = await service.list_goals(current_user.id, date.today())
    updated = next(p for p in progress if p.goal.id == goal_id)
    await db.commit()
    return _goal_response(updated)
