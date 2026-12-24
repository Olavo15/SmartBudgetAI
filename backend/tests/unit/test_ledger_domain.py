import uuid
from decimal import Decimal

import pytest

from app.modules.accounts.domain import (
    AccountType,
    InvalidLineError,
    LineInput,
    UnbalancedEntryError,
    account_balance,
    normal_balance_sign,
    validate_entry_lines,
)


def make_line(amount: str, currency: str = "BRL", account_type: AccountType = AccountType.ASSET) -> LineInput:
    return LineInput(
        account_id=uuid.uuid4(), account_type=account_type, amount=Decimal(amount), currency=currency
    )


def test_requires_at_least_two_lines():
    with pytest.raises(InvalidLineError):
        validate_entry_lines([make_line("100")])


def test_rejects_zero_amount_line():
    with pytest.raises(InvalidLineError):
        validate_entry_lines([make_line("0"), make_line("0")])


def test_rejects_unbalanced_entry():
    with pytest.raises(UnbalancedEntryError):
        validate_entry_lines([make_line("100"), make_line("-50")])


def test_accepts_balanced_entry():
    validate_entry_lines([make_line("100"), make_line("-100")])


def test_accepts_balanced_entry_with_multiple_currencies():
    lines = [
        make_line("100", currency="BRL"),
        make_line("-100", currency="BRL"),
        make_line("50", currency="USD"),
        make_line("-50", currency="USD"),
    ]
    validate_entry_lines(lines)


def test_rejects_when_one_currency_is_unbalanced():
    lines = [
        make_line("100", currency="BRL"),
        make_line("-100", currency="BRL"),
        make_line("50", currency="USD"),
        make_line("-40", currency="USD"),
    ]
    with pytest.raises(UnbalancedEntryError):
        validate_entry_lines(lines)


@pytest.mark.parametrize(
    "account_type,expected_sign",
    [
        (AccountType.ASSET, 1),
        (AccountType.EXPENSE, 1),
        (AccountType.LIABILITY, -1),
        (AccountType.EQUITY, -1),
        (AccountType.INCOME, -1),
    ],
)
def test_normal_balance_sign(account_type: AccountType, expected_sign: int):
    assert normal_balance_sign(account_type) == expected_sign


def test_account_balance_for_debit_normal_account():
    assert account_balance(AccountType.ASSET, [Decimal("100"), Decimal("-30")]) == Decimal("70")


def test_account_balance_for_credit_normal_account():
    assert account_balance(AccountType.INCOME, [Decimal("-100"), Decimal("20")]) == Decimal("80")


def test_decimal_precision_is_preserved():
    result = account_balance(AccountType.ASSET, [Decimal("10.10"), Decimal("0.05")])
    assert result == Decimal("10.15")
