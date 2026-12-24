"""A5 — campos monetários/nome/moeda recusam entradas fora dos limites reais
das colunas (Numeric(18, 2), String(120), String(3)) em vez de deixar o
Postgres estourar com um 500 cru (ou, pior, arredondar em silêncio)."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.transactions.schemas import ExpenseCreateRequest


def _base_payload(**overrides):
    payload = dict(
        description="Mercado",
        occurred_on="2026-12-01",
        amount="50.00",
        from_account_id="00000000-0000-0000-0000-000000000001",
        expense_account_id="00000000-0000-0000-0000-000000000002",
        currency="BRL",
    )
    payload.update(overrides)
    return payload


def test_rejects_amount_with_more_than_two_decimal_places_instead_of_silently_rounding():
    """Antes: 0.004 respondia 201 e era gravado como 0.00 (o Postgres
    arredondava em silêncio). Agora o Pydantic recusa antes de chegar lá."""
    with pytest.raises(ValidationError):
        ExpenseCreateRequest(**_base_payload(amount="0.004"))


def test_rejects_amount_with_too_many_digits_instead_of_a_raw_500():
    with pytest.raises(ValidationError):
        ExpenseCreateRequest(**_base_payload(amount="1" * 20))


def test_rejects_name_longer_than_the_column_instead_of_a_raw_500():
    with pytest.raises(ValidationError):
        ExpenseCreateRequest(**_base_payload(description="x" * 256))


def test_rejects_currency_with_more_than_three_letters_instead_of_a_raw_500():
    with pytest.raises(ValidationError):
        ExpenseCreateRequest(**_base_payload(currency="BRLBR"))


def test_accepts_a_well_formed_payload():
    request = ExpenseCreateRequest(**_base_payload())
    assert request.amount == Decimal("50.00")
