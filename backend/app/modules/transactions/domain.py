import uuid
from enum import Enum


class CategoryKind(str, Enum):
    INCOME = "income"
    EXPENSE = "expense"


class TransactionKind(str, Enum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


class InvalidTransferError(ValueError):
    pass


def validate_transfer(from_account_id: uuid.UUID, to_account_id: uuid.UUID) -> None:
    if from_account_id == to_account_id:
        raise InvalidTransferError("Uma transferência exige contas de origem e destino diferentes.")
