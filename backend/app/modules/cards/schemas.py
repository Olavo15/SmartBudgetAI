import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import CurrencyCode, Description, Money, Name
from app.modules.cards.domain import CardInstallmentStatus, InvoiceStatus


class CardCreateRequest(BaseModel):
    name: Name
    credit_limit: Money
    closing_day: int
    due_day: int
    liability_account_id: uuid.UUID


class CardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    credit_limit: Decimal
    closing_day: int
    due_day: int
    liability_account_id: uuid.UUID
    is_active: bool


class CardUpdateRequest(BaseModel):
    name: Name | None = None
    credit_limit: Money | None = None
    closing_day: int | None = None
    due_day: int | None = None
    is_active: bool | None = None


class CardAvailableLimitResponse(BaseModel):
    card_id: uuid.UUID
    available_limit: Decimal


class CardPurchaseCreateRequest(BaseModel):
    description: Description
    purchase_date: date
    total_amount: Money
    expense_account_id: uuid.UUID
    installments_count: int = Field(default=1, ge=1, le=72)
    currency: CurrencyCode = "BRL"
    # BL-06: sem isto, uma compra de cartão nunca contava no orçamento da
    # categoria (ver CardService.register_purchase).
    category_id: uuid.UUID | None = None


class CardPurchaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    description: str
    purchase_date: date
    total_amount: Decimal
    is_reversed: bool
    category_id: uuid.UUID | None


class InvoiceResponse(BaseModel):
    id: uuid.UUID
    period_start: date
    closing_date: date
    due_date: date
    status: InvoiceStatus


class CardInstallmentResponse(BaseModel):
    id: uuid.UUID
    installment_number: int
    amount: Decimal
    due_date: date
    status: CardInstallmentStatus
    purchase_id: uuid.UUID
    purchase_description: str
    purchase_date: date


class CardOverviewResponse(BaseModel):
    card: CardResponse
    current_invoice: InvoiceResponse | None
    current_invoice_outstanding: Decimal
    available_limit: Decimal
    future_installments_total: Decimal
    next_invoice_total: Decimal
