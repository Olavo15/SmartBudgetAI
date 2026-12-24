import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.core.money import CurrencyCode, Description, Money, Name
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.models import CategoryKind


class CategoryCreateRequest(BaseModel):
    name: Name
    kind: CategoryKind


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: CategoryKind


class ExpenseCreateRequest(BaseModel):
    description: Description
    occurred_on: date
    amount: Money
    from_account_id: uuid.UUID
    expense_account_id: uuid.UUID
    category_id: uuid.UUID | None = None
    currency: CurrencyCode = "BRL"


class IncomeCreateRequest(BaseModel):
    description: Description
    occurred_on: date
    amount: Money
    to_account_id: uuid.UUID
    income_account_id: uuid.UUID
    category_id: uuid.UUID | None = None
    currency: CurrencyCode = "BRL"


class TransferCreateRequest(BaseModel):
    description: Description
    occurred_on: date
    amount: Money
    from_account_id: uuid.UUID
    to_account_id: uuid.UUID
    currency: CurrencyCode = "BRL"


class RecategorizeRequest(BaseModel):
    category_id: uuid.UUID


class TransactionUpdateRequest(BaseModel):
    description: Description | None = None
    occurred_on: date | None = None
    amount: Money | None = None
    category_id: uuid.UUID | None = None
    clear_category: bool = False


class TransactionResponse(BaseModel):
    id: uuid.UUID
    journal_entry_id: uuid.UUID
    category_id: uuid.UUID | None
    kind: TransactionKind
    is_reconciled: bool
    description: str
    occurred_on: date
    amount: Decimal
    currency: str
    category_name: str | None
    account_label: str
