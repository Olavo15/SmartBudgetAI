import uuid
from datetime import date
from decimal import Decimal

from app.modules.accounts.domain import AccountType
from app.modules.smartai.tools import _json_safe


def test_json_safe_converts_decimal_to_string():
    assert _json_safe(Decimal("19.90")) == "19.90"


def test_json_safe_converts_date_to_isoformat():
    assert _json_safe(date(2026, 11, 30)) == "2026-11-30"


def test_json_safe_converts_uuid_to_string():
    value = uuid.uuid4()
    assert _json_safe(value) == str(value)


def test_json_safe_converts_enum_to_value():
    assert _json_safe(AccountType.ASSET) == "asset"


def test_json_safe_recurses_into_nested_structures():
    nested = {"contas": [{"saldo": Decimal("10.00"), "tipo": AccountType.EXPENSE, "id": None}]}
    assert _json_safe(nested) == {"contas": [{"saldo": "10.00", "tipo": "expense", "id": None}]}


def test_json_safe_passes_through_plain_values():
    assert _json_safe("texto") == "texto"
    assert _json_safe(42) == 42
    assert _json_safe(None) is None
