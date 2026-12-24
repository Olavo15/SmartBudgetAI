"""Regressão A17: apagar o horário silencioso exibia "Preferências
salvas.", mas o servidor mantinha os valores antigos — o schema usava
`None` como default de verdade, então `quiet_hours_start: null` no corpo
da requisição era indistinguível de simplesmente não enviar o campo."""

from app.modules.notifications.schemas import NotificationPreferenceUpdateRequest


def test_explicit_null_field_is_present_in_model_fields_set():
    payload = NotificationPreferenceUpdateRequest.model_validate({"quiet_hours_start": None})
    assert "quiet_hours_start" in payload.model_fields_set
    assert "quiet_hours_end" not in payload.model_fields_set

    fields = payload.model_dump(include=payload.model_fields_set)
    assert fields == {"quiet_hours_start": None}


def test_omitted_field_is_absent_from_model_fields_set():
    payload = NotificationPreferenceUpdateRequest.model_validate({"enabled": False})
    assert "quiet_hours_start" not in payload.model_fields_set

    fields = payload.model_dump(include=payload.model_fields_set)
    assert "quiet_hours_start" not in fields
    assert fields == {"enabled": False}


def test_quiet_hours_outside_valid_range_is_rejected():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        NotificationPreferenceUpdateRequest.model_validate({"quiet_hours_start": 99})
