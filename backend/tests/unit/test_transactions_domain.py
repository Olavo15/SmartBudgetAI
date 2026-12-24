import uuid

import pytest

from app.modules.transactions.domain import InvalidTransferError, validate_transfer


def test_transfer_between_different_accounts_is_accepted():
    validate_transfer(uuid.uuid4(), uuid.uuid4())


def test_transfer_to_same_account_is_rejected():
    account_id = uuid.uuid4()
    with pytest.raises(InvalidTransferError):
        validate_transfer(account_id, account_id)
