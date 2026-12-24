from decimal import Decimal

import pytest

from app.modules.payments.domain import InvalidAllocationError, OverpaymentError, validate_allocation_amount


def test_allocation_matching_outstanding_amount_is_accepted():
    validate_allocation_amount(Decimal("100.00"), Decimal("100.00"))


def test_allocation_exceeding_outstanding_amount_is_rejected():
    with pytest.raises(OverpaymentError):
        validate_allocation_amount(Decimal("150.00"), Decimal("100.00"))


def test_zero_allocation_is_rejected():
    with pytest.raises(InvalidAllocationError):
        validate_allocation_amount(Decimal("0.00"), Decimal("100.00"))


def test_negative_allocation_is_rejected():
    with pytest.raises(InvalidAllocationError):
        validate_allocation_amount(Decimal("-10.00"), Decimal("100.00"))
