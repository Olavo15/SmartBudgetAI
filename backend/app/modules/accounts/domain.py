import uuid
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class AccountType(str, Enum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"


_DEBIT_NORMAL = {AccountType.ASSET, AccountType.EXPENSE}


def normal_balance_sign(account_type: AccountType) -> int:
    """1 quando o saldo normal da conta é devedor, -1 quando é credor."""
    return 1 if account_type in _DEBIT_NORMAL else -1


@dataclass(frozen=True)
class LineInput:
    account_id: uuid.UUID
    account_type: AccountType
    amount: Decimal
    currency: str


class InvalidLineError(ValueError):
    pass


class UnbalancedEntryError(ValueError):
    pass


def validate_entry_lines(lines: list[LineInput]) -> None:
    """Um lançamento deve ter ao menos duas linhas e somar zero por moeda."""
    if len(lines) < 2:
        raise InvalidLineError("Um lançamento precisa de ao menos duas linhas.")

    totals_by_currency: dict[str, Decimal] = {}
    for line in lines:
        if line.amount == 0:
            raise InvalidLineError("O valor de uma linha não pode ser zero.")
        totals_by_currency[line.currency] = totals_by_currency.get(line.currency, Decimal("0")) + line.amount

    for currency, total in totals_by_currency.items():
        if total != 0:
            raise UnbalancedEntryError(f"Lançamento desbalanceado em {currency}: soma = {total}.")


def account_balance(account_type: AccountType, line_amounts: list[Decimal]) -> Decimal:
    return normal_balance_sign(account_type) * sum(line_amounts, Decimal("0"))
