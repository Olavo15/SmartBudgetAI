from decimal import Decimal
from enum import Enum


class PaymentTargetType(str, Enum):
    OBLIGATION = "obligation"
    DEBT_INSTALLMENT = "debt_installment"
    INVOICE = "invoice"


class OverpaymentError(ValueError):
    pass


class InvalidAllocationError(ValueError):
    pass


def validate_allocation_amount(allocation_amount: Decimal, outstanding_amount: Decimal) -> None:
    if allocation_amount <= 0:
        raise InvalidAllocationError("O valor alocado deve ser positivo.")
    if allocation_amount > outstanding_amount:
        raise OverpaymentError(
            f"Alocação de {allocation_amount} excede o saldo devedor de {outstanding_amount}."
        )
