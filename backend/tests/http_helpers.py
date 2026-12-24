"""D1: helpers compartilhados pelos testes que batem na API por HTTP de
verdade (ver `asgi_client`/`asgi_client_factory` em conftest.py), para não
repetir o fluxo de cadastro/login e a leitura das contas padrão em cada
teste."""

import httpx

from app.modules.identity.schemas import CURRENT_TERMS_VERSION

_STRONG_PASSWORD = "Senha-Forte-123!"


async def register_and_login(client: httpx.AsyncClient, email: str) -> str:
    """Cadastra um usuário novo e devolve o token de sessão (Bearer) — o
    cadastro já cria as contas/categorias padrão (B10), então a maioria dos
    testes não precisa criar nada antes de lançar uma transação."""
    register_response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": _STRONG_PASSWORD,
            "name": "Teste HTTP",
            "terms_version": CURRENT_TERMS_VERSION,
        },
    )
    assert register_response.status_code == 201, register_response.text

    login_response = await client.post("/api/v1/auth/login", json={"email": email, "password": _STRONG_PASSWORD})
    assert login_response.status_code == 200, login_response.text
    body = login_response.json()
    assert not body["mfa_required"]
    return body["access_token"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def get_account_id_by_name(client: httpx.AsyncClient, token: str, name: str) -> str:
    response = await client.get("/api/v1/accounts", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    for account in response.json():
        if account["name"] == name:
            return account["id"]
    raise AssertionError(f"Conta padrão {name!r} não encontrada entre as contas do usuário: {response.json()}")
