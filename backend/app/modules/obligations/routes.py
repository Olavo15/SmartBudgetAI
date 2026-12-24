import uuid
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.obligations.domain import effective_status
from app.modules.obligations.models import Obligation
from app.modules.obligations.schemas import (
    GenerateOccurrencesRequest,
    ObligationCreateRequest,
    ObligationResponse,
    RecurringRuleCreateRequest,
    RecurringRuleEndRequest,
    RecurringRuleResponse,
    RecurringRuleUpdateRequest,
)
from app.modules.obligations.service import ObligationService

router = APIRouter(tags=["obligations"])


def get_obligation_service(session: AsyncSession = Depends(get_db_session)) -> ObligationService:
    return ObligationService(session)


def _to_response(obligation: Obligation, today: date) -> ObligationResponse:
    return ObligationResponse(
        id=obligation.id,
        name=obligation.name,
        amount=obligation.amount,
        due_date=obligation.due_date,
        status=effective_status(obligation.status, obligation.due_date, today),
        recurring_rule_id=obligation.recurring_rule_id,
        liability_account_id=obligation.liability_account_id,
        category_id=obligation.category_id,
    )


@router.get("/obligations", response_model=list[ObligationResponse])
async def list_obligations(
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
) -> list[ObligationResponse]:
    today = date.today()
    obligations = await service.list_obligations(current_user.id)
    return [_to_response(o, today) for o in obligations]


@router.post("/obligations", response_model=ObligationResponse, status_code=201)
async def create_obligation(
    payload: ObligationCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
) -> ObligationResponse:
    obligation = await service.create_obligation(
        current_user.id,
        payload.name,
        payload.amount,
        payload.due_date,
        payload.expense_account_id,
        payload.liability_account_id,
        payload.currency,
        payload.category_id,
    )
    await db.commit()
    return _to_response(obligation, date.today())


@router.post("/obligations/{obligation_id}/cancel", response_model=ObligationResponse)
async def cancel_obligation(
    obligation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
) -> ObligationResponse:
    obligation = await service.cancel(current_user.id, obligation_id)
    await db.commit()
    return _to_response(obligation, date.today())


@router.get("/recurring-rules", response_model=list[RecurringRuleResponse])
async def list_recurring_rules(
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
) -> list[RecurringRuleResponse]:
    return await service.list_rules(current_user.id)


@router.post("/recurring-rules", response_model=RecurringRuleResponse, status_code=201)
async def create_recurring_rule(
    payload: RecurringRuleCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
):
    rule = await service.create_rule(
        current_user.id,
        payload.name,
        payload.amount,
        payload.frequency,
        payload.start_date,
        payload.expense_account_id,
        payload.liability_account_id,
        payload.end_date,
        payload.currency,
        payload.category_id,
    )
    await db.commit()
    return rule


@router.patch("/recurring-rules/{rule_id}", response_model=RecurringRuleResponse)
async def update_recurring_rule(
    rule_id: uuid.UUID,
    payload: RecurringRuleUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
):
    rule = await service.update_rule(current_user.id, rule_id, payload.name, payload.amount, payload.end_date)
    await db.commit()
    return rule


@router.post("/recurring-rules/{rule_id}/end", response_model=RecurringRuleResponse)
async def end_recurring_rule(
    rule_id: uuid.UUID,
    payload: RecurringRuleEndRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
):
    rule = await service.end_rule(current_user.id, rule_id, payload.end_date)
    await db.commit()
    return rule


@router.post(
    "/recurring-rules/{rule_id}/generate", response_model=list[ObligationResponse], status_code=201
)
async def generate_occurrences(
    rule_id: uuid.UUID,
    payload: GenerateOccurrencesRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: ObligationService = Depends(get_obligation_service),
) -> list[ObligationResponse]:
    created = await service.generate_occurrences(current_user.id, rule_id, payload.up_to, payload.currency)
    await db.commit()
    today = date.today()
    return [_to_response(o, today) for o in created]
