import uuid
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, field_validator

from app.core.money import CurrencyCode, Money, Name
from app.modules.obligations.domain import ObligationStatus, RecurrenceFrequency

_MAX_GENERATE_HORIZON_DAYS = 730


class RecurringRuleCreateRequest(BaseModel):
    name: Name
    amount: Money
    frequency: RecurrenceFrequency
    start_date: date
    expense_account_id: uuid.UUID
    liability_account_id: uuid.UUID
    end_date: date | None = None
    currency: CurrencyCode = "BRL"
    # BL-06: sem isto, uma conta recorrente (aluguel, academia etc.) nunca
    # contava no orçamento da categoria (ver ObligationService.create_rule).
    category_id: uuid.UUID | None = None


class RecurringRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    amount: Decimal
    frequency: RecurrenceFrequency
    start_date: date
    end_date: date | None
    expense_account_id: uuid.UUID
    liability_account_id: uuid.UUID
    category_id: uuid.UUID | None


class RecurringRuleUpdateRequest(BaseModel):
    name: Name | None = None
    amount: Money | None = None
    end_date: date | None = None


class RecurringRuleEndRequest(BaseModel):
    # BL-05: "Só esta" cancela apenas a ocorrência atual (ver
    # cancel_obligation, já existente); "Esta e as próximas" também chama
    # esta rota, com end_date = véspera da ocorrência cancelada, para a
    # regra não gerar mais nenhuma depois dela.
    end_date: date


class ObligationCreateRequest(BaseModel):
    name: Name
    amount: Money
    due_date: date
    expense_account_id: uuid.UUID
    liability_account_id: uuid.UUID
    currency: CurrencyCode = "BRL"
    # BL-06: sem isto, uma obrigação (conta a pagar) nunca contava no
    # orçamento da categoria (ver ObligationService.create_obligation).
    category_id: uuid.UUID | None = None


class ObligationResponse(BaseModel):
    id: uuid.UUID
    name: str
    amount: Decimal
    due_date: date
    status: ObligationStatus
    recurring_rule_id: uuid.UUID | None
    liability_account_id: uuid.UUID
    category_id: uuid.UUID | None


class GenerateOccurrencesRequest(BaseModel):
    up_to: date
    currency: CurrencyCode = "BRL"

    @field_validator("up_to")
    @classmethod
    def _limit_horizon(cls, value: date) -> date:
        # Sem limite, um `up_to` muito distante (ex.: ano 9999) tenta gerar
        # dezenas de milhares de ocorrências recorrentes numa chamada só.
        limit = date.today() + timedelta(days=_MAX_GENERATE_HORIZON_DAYS)
        if value > limit:
            raise ValueError(f"up_to não pode passar de {limit.isoformat()} (máximo de 2 anos à frente).")
        return value
