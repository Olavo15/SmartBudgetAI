from enum import Enum


class DebtStatus(str, Enum):
    ACTIVE = "active"
    SETTLED = "settled"
    CANCELED = "canceled"


class InstallmentStatus(str, Enum):
    PENDING = "pending"
    PAID = "paid"
