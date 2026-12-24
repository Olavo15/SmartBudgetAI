import json

import pytest
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError

from app.main import database_constraint_error_handler, validation_error_handler


@pytest.mark.asyncio
async def test_validation_error_response_never_leaks_submitted_input():
    """Regressão A6: o 422 padrão do FastAPI/Pydantic inclui `input` (o
    valor bruto submetido) por campo — para um campo de senha, isso
    mostrava a senha em texto puro na tela de erro."""
    exc = RequestValidationError(
        [
            {
                "type": "value_error",
                "loc": ("body", "password"),
                "msg": "A senha deve ter ao menos um caractere especial.",
                "input": "Segredo1ç",
            }
        ]
    )

    response = await validation_error_handler(request=None, exc=exc)
    body = json.loads(bytes(response.body))

    assert response.status_code == 422
    assert "Segredo1ç" not in json.dumps(body)
    assert body["error"]["code"] == "validation_error"
    assert "senha" in body["error"]["fields"]["password"].lower() or body["error"]["fields"]["password"]
    assert body["error"]["fields"]["password"] == "A senha deve ter ao menos um caractere especial."


@pytest.mark.asyncio
async def test_validation_error_response_summarizes_every_field():
    exc = RequestValidationError(
        [
            {"type": "greater_than", "loc": ("body", "amount"), "msg": "Input should be greater than 0", "input": -50},
            {"type": "missing", "loc": ("body", "name"), "msg": "Field required", "input": {}},
        ]
    )

    response = await validation_error_handler(request=None, exc=exc)
    body = json.loads(bytes(response.body))

    assert body["error"]["fields"]["amount"] == "Input should be greater than 0"
    assert body["error"]["fields"]["name"] == "Field required"
    assert "amount" in body["error"]["message"]
    assert "name" in body["error"]["message"]
    assert "-50" not in json.dumps(body)


@pytest.mark.asyncio
async def test_database_constraint_error_never_leaks_the_raw_driver_message():
    """Regressão A5 — rede de segurança: se um valor escapar da validação
    do schema e estourar uma constraint/overflow no banco, a resposta
    precisa continuar sendo um 422 estruturado, nunca o texto cru do
    driver (que pode incluir nomes de coluna/constraint/valores)."""
    exc = IntegrityError(
        "INSERT INTO accounts (...) VALUES (...)",
        {"name": "segredo-interno-da-constraint"},
        Exception("duplicate key value violates unique constraint"),
    )

    response = await database_constraint_error_handler(request=None, exc=exc)
    body = json.loads(bytes(response.body))

    assert response.status_code == 422
    assert body["error"]["code"] == "validation_error"
    assert "segredo-interno-da-constraint" not in json.dumps(body)
    assert "constraint" not in json.dumps(body).lower()
