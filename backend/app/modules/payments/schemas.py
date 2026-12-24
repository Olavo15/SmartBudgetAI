import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.core.money import CurrencyCode, Description, Money
from app.modules.payments.domain import PaymentTargetType


class AllocationRequest(BaseModel):
    target_type: PaymentTargetType
    target_id: uuid.UUID
    amount: Money


class PaymentCreateRequest(BaseModel):
    description: Description
    paid_on: date
    source_account_id: uuid.UUID
    allocations: list[AllocationRequest]
    currency: CurrencyCode = "BRL"


class AllocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    target_type: PaymentTargetType
    target_id: uuid.UUID
    amount: Decimal


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    description: str
    paid_on: date
    source_account_id: uuid.UUID
    total_amount: Decimal
    allocations: list[AllocationResponse]
    reversed_at: datetime | None
