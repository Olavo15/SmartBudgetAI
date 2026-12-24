from decimal import Decimal

import pytest

from app.core.money import split_amount


def test_split_evenly_divisible_amount():
    assert split_amount(Decimal("90.00"), 3) == [Decimal("30.00"), Decimal("30.00"), Decimal("30.00")]


def test_split_distributes_residual_cents_to_first_installments():
    parts = split_amount(Decimal("100.00"), 3)
    assert parts == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]
    assert sum(parts) == Decimal("100.00")


def test_split_with_single_installment_returns_full_amount():
    assert split_amount(Decimal("57.91"), 1) == [Decimal("57.91")]


def test_split_rejects_non_positive_parts():
    with pytest.raises(ValueError):
        split_amount(Decimal("10.00"), 0)


@pytest.mark.parametrize("total,parts", [("0.01", 3), ("1234.56", 7), ("999.99", 4)])
def test_split_sum_always_matches_total(total: str, parts: int):
    assert sum(split_amount(Decimal(total), parts)) == Decimal(total)
