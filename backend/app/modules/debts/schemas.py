import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import CurrencyCode, Money, Name, NonNegativeMoney
from app.modules.debts.domain import DebtStatus, InstallmentStatus


class DebtCreateRequest(BaseModel):
    name: Name
    principal_amount: Money
    number_of_installments: int = Field(ge=1, le=480)
    first_due_date: date
    # A15: opcional só quando is_pre_existing=True (checado de novo no
    # serviço — ver DebtService.create_debt) — uma dívida já existente não
    # recebe caixa novo, então não há conta de origem para declarar.
    cash_account_id: uuid.UUID | None = None
    liability_account_id: uuid.UUID
    total_interest: NonNegativeMoney = Decimal("0")
    # Espelha Numeric(9, 4) (ver app/modules/debts/models.py) — taxa em %,
    # precisão diferente de valor monetário.
    interest_rate: Decimal | None = Field(default=None, ge=0, max_digits=9, decimal_places=4)
    interest_expense_account_id: uuid.UUID | None = None
    currency: CurrencyCode = "BRL"
    # A15: quando o dinheiro de verdade entrou (ou quando a dívida
    # começou, se já existente) — por padrão igual a first_due_date só
    # para não quebrar clientes antigos que não enviam o campo.
    contracted_on: date | None = None
    is_pre_existing: bool = False


class DebtResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    principal_amount: Decimal
    interest_rate: Decimal | None
    status: DebtStatus
    liability_account_id: uuid.UUID
    interest_expense_account_id: uuid.UUID | None


class DebtInstallmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    installment_number: int
    due_date: date
    principal_component: Decimal
    interest_component: Decimal
    status: InstallmentStatus
