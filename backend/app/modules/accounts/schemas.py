import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.core.money import CurrencyCode, Description, NonNegativeMoney, Name, SignedMoney
from app.modules.accounts.domain import AccountType


class AccountCreateRequest(BaseModel):
    name: Name
    type: AccountType
    currency: CurrencyCode = "BRL"
    # B10 (ponto 3): "Quanto você tem hoje?" — o saldo que o usuário já tinha
    # antes de usar o app, lançado contra a conta de patrimônio inicial (ver
    # LedgerService.create_account) para o patrimônio líquido não nascer
    # artificialmente negativo no primeiro gasto.
    initial_balance: NonNegativeMoney | None = None


class AccountUpdateRequest(BaseModel):
    name: Name | None = None
    is_active: bool | None = None


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    type: AccountType
    currency: str
    is_active: bool
    # A16: incluído aqui para a tela de Contas não precisar de uma chamada
    # HTTP por conta (ver packages/app-ui/src/pages/accounts.rs) — N
    # contas antes significavam N requisições a GET /accounts/{id}/balance
    # só para montar a lista.
    balance: Decimal


class AccountBalanceResponse(BaseModel):
    account_id: uuid.UUID
    balance: Decimal
    currency: str


class JournalLineRequest(BaseModel):
    account_id: uuid.UUID
    # A5: mesma precisão de Money (espelha Numeric(18, 2)), mas sem gt=0 —
    # uma linha de lançamento é deliberadamente assinada (débito positivo,
    # crédito negativo).
    amount: SignedMoney
    currency: CurrencyCode = "BRL"


class JournalEntryCreateRequest(BaseModel):
    description: Description
    occurred_on: date
    lines: list[JournalLineRequest]


class JournalEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    description: str
    occurred_on: date
    reverses_entry_id: uuid.UUID | None
