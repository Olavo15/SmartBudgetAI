import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.debts.schemas import DebtCreateRequest, DebtInstallmentResponse, DebtResponse
from app.modules.debts.service import DebtService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(prefix="/debts", tags=["debts"])


def get_debt_service(session: AsyncSession = Depends(get_db_session)) -> DebtService:
    return DebtService(session)


@router.get("", response_model=list[DebtResponse])
async def list_debts(
    current_user: User = Depends(get_current_user),
    service: DebtService = Depends(get_debt_service),
) -> list:
    return await service.list_debts(current_user.id)


@router.post("", response_model=DebtResponse, status_code=201)
async def create_debt(
    payload: DebtCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: DebtService = Depends(get_debt_service),
):
    debt = await service.create_debt(
        current_user.id,
        payload.name,
        payload.principal_amount,
        payload.number_of_installments,
        payload.first_due_date,
        payload.cash_account_id,
        payload.liability_account_id,
        payload.total_interest,
        payload.interest_rate,
        payload.interest_expense_account_id,
        payload.currency,
        payload.contracted_on,
        payload.is_pre_existing,
    )
    await db.commit()
    return debt


@router.get("/{debt_id}/installments", response_model=list[DebtInstallmentResponse])
async def list_installments(
    debt_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: DebtService = Depends(get_debt_service),
) -> list:
    return await service.list_installments(current_user.id, debt_id)


@router.post("/{debt_id}/cancel", response_model=DebtResponse)
async def cancel_debt(
    debt_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: DebtService = Depends(get_debt_service),
):
    debt = await service.cancel(current_user.id, debt_id)
    await db.commit()
    return debt
