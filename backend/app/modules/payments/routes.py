from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.payments.schemas import PaymentCreateRequest, PaymentResponse
from app.modules.payments.service import AllocationInput, PaymentService

router = APIRouter(prefix="/payments", tags=["payments"])


def get_payment_service(session: AsyncSession = Depends(get_db_session)) -> PaymentService:
    return PaymentService(session)


@router.get("", response_model=list[PaymentResponse])
async def list_payments(
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
) -> list:
    return await service.list_payments(current_user.id)


@router.post("", response_model=PaymentResponse, status_code=201)
async def create_payment(
    payload: PaymentCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
):
    allocations = [
        AllocationInput(target_type=a.target_type, target_id=a.target_id, amount=a.amount)
        for a in payload.allocations
    ]
    payment = await service.register_payment(
        current_user.id,
        payload.description,
        payload.paid_on,
        payload.source_account_id,
        allocations,
        payload.currency,
    )
    await db.commit()
    return payment
