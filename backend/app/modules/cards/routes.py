import uuid
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.cards.domain import effective_invoice_status
from app.modules.cards.models import Invoice
from app.modules.cards.schemas import (
    CardAvailableLimitResponse,
    CardCreateRequest,
    CardInstallmentResponse,
    CardOverviewResponse,
    CardPurchaseCreateRequest,
    CardPurchaseResponse,
    CardResponse,
    CardUpdateRequest,
    InvoiceResponse,
)
from app.modules.cards.service import CardService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(prefix="/cards", tags=["cards"])


def get_card_service(session: AsyncSession = Depends(get_db_session)) -> CardService:
    return CardService(session)


def _invoice_response(invoice: Invoice, today: date) -> InvoiceResponse:
    return InvoiceResponse(
        id=invoice.id,
        period_start=invoice.period_start,
        closing_date=invoice.closing_date,
        due_date=invoice.due_date,
        status=effective_invoice_status(invoice.status, invoice.closing_date, today),
    )


@router.get("", response_model=list[CardResponse])
async def list_cards(
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
) -> list:
    return await service.list_cards(current_user.id)


@router.post("", response_model=CardResponse, status_code=201)
async def create_card(
    payload: CardCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
):
    card = await service.create_card(
        current_user.id,
        payload.name,
        payload.credit_limit,
        payload.closing_day,
        payload.due_day,
        payload.liability_account_id,
    )
    await db.commit()
    return card


@router.patch("/{card_id}", response_model=CardResponse)
async def update_card(
    card_id: uuid.UUID,
    payload: CardUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
):
    card = await service.update_card(
        current_user.id,
        card_id,
        name=payload.name,
        credit_limit=payload.credit_limit,
        closing_day=payload.closing_day,
        due_day=payload.due_day,
        is_active=payload.is_active,
    )
    await db.commit()
    return card


@router.delete("/{card_id}", status_code=204)
async def delete_card(
    card_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
) -> None:
    await service.delete_card(current_user.id, card_id)
    await db.commit()


@router.get("/{card_id}/available-limit", response_model=CardAvailableLimitResponse)
async def get_available_limit(
    card_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
) -> CardAvailableLimitResponse:
    available = await service.available_limit(current_user.id, card_id)
    return CardAvailableLimitResponse(card_id=card_id, available_limit=available)


@router.post("/{card_id}/purchases", response_model=CardPurchaseResponse, status_code=201)
async def create_purchase(
    card_id: uuid.UUID,
    payload: CardPurchaseCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
):
    purchase = await service.register_purchase(
        current_user.id,
        card_id,
        payload.description,
        payload.purchase_date,
        payload.total_amount,
        payload.expense_account_id,
        payload.installments_count,
        payload.currency,
        payload.category_id,
    )
    await db.commit()
    return purchase


@router.post("/purchases/{purchase_id}/reverse", response_model=CardPurchaseResponse)
async def reverse_purchase(
    purchase_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
):
    purchase = await service.reverse_purchase(current_user.id, purchase_id)
    await db.commit()
    return purchase


@router.get("/{card_id}/invoices", response_model=list[InvoiceResponse])
async def list_invoices(
    card_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
) -> list[InvoiceResponse]:
    invoices = await service.list_invoices(current_user.id, card_id)
    today = date.today()
    return [_invoice_response(invoice, today) for invoice in invoices]


@router.get("/{card_id}/overview", response_model=CardOverviewResponse)
async def get_card_overview(
    card_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
) -> CardOverviewResponse:
    overview = await service.get_card_overview(current_user.id, card_id)
    today = date.today()
    return CardOverviewResponse(
        card=CardResponse.model_validate(overview.card),
        current_invoice=(
            _invoice_response(overview.current_invoice, today)
            if overview.current_invoice is not None
            else None
        ),
        current_invoice_outstanding=overview.current_invoice_outstanding,
        available_limit=overview.available_limit,
        future_installments_total=overview.future_installments_total,
        next_invoice_total=overview.next_invoice_total,
    )


@router.get("/invoices/{invoice_id}/installments", response_model=list[CardInstallmentResponse])
async def list_invoice_installments(
    invoice_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: CardService = Depends(get_card_service),
) -> list[CardInstallmentResponse]:
    details = await service.list_invoice_installments(current_user.id, invoice_id)
    return [
        CardInstallmentResponse(
            id=detail.installment.id,
            installment_number=detail.installment.installment_number,
            amount=detail.installment.amount,
            due_date=detail.installment.due_date,
            status=detail.installment.status,
            purchase_id=detail.installment.purchase_id,
            purchase_description=detail.purchase_description,
            purchase_date=detail.purchase_date,
        )
        for detail in details
    ]
