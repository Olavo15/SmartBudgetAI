import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.pagination import InvalidCursorError, decode_date_cursor, encode_date_cursor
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
    response: Response,
    cursor: str | None = Query(None, description="Cursor da próxima página (ver cabeçalho X-Next-Cursor)."),
    limit: int = Query(200, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
) -> list:
    # D4: mesmo raciocínio de transactions/routes.py — paginação por
    # keyset (paid_on, id), opcional e sem mudar o formato da resposta.
    try:
        before = decode_date_cursor(cursor) if cursor else None
    except InvalidCursorError as exc:
        raise ValidationAppError(str(exc)) from exc
    payments = await service.list_payments(current_user.id, before=before, limit=limit)
    if len(payments) == limit:
        response.headers["X-Next-Cursor"] = encode_date_cursor(payments[-1].paid_on, payments[-1].id)
    return payments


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


@router.post("/{payment_id}/reverse", response_model=PaymentResponse)
async def reverse_payment(
    payment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
):
    payment = await service.reverse_payment(current_user.id, payment_id)
    await db.commit()
    return payment
