"""Regressão A13: `months` sem teto permitia `months=0`/negativo (500, faixa
de datas vazia/invertida) e `months` muito grande (500, consulta carésima)
nas quatro rotas que o aceitam. Testa só a validação do parâmetro em si via
TestClient, sem bater no banco de verdade — autenticação é sobrescrita para
isolar exatamente a camada de `Query(ge=1, le=36)`; os serviços nunca
precisam ser chamados porque a validação do parâmetro falha antes disso."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User


def _fake_user() -> User:
    return User(id=uuid.uuid4(), email="months-bounds@example.com", name="Teste", password_hash="x")


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = _fake_user
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/reports/net-worth-history",
        "/api/v1/reports/overview",
        "/api/v1/behavior/recurring-patterns",
        "/api/v1/behavior/category-habits",
    ],
)
@pytest.mark.parametrize("months", [0, -1, 37, 30000])
def test_months_outside_bounds_is_rejected_with_422(client: TestClient, path: str, months: int):
    response = client.get(path, params={"months": months})
    assert response.status_code == 422
