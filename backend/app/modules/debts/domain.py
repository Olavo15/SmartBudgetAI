from enum import Enum


class DebtStatus(str, Enum):
    ACTIVE = "active"
    SETTLED = "settled"
    CANCELED = "canceled"


class InstallmentStatus(str, Enum):
    PENDING = "pending"
    PAID = "paid"
    # BL-04: liberada ao cancelar uma dívida (ver DebtService.cancel) — uma
    # dívida sem parcelas pagas pode ser cancelada por inteiro, estornando
    # a contratação.
    CANCELED = "canceled"
