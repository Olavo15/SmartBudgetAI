"""D1: fluxo de autenticação por HTTP de verdade (ASGI), autenticando como
a role restrita por RLS — não só IdentityService chamado direto com
db_session (role dona, sem RLS)."""

import httpx
import pytest

from tests.http_helpers import auth_headers, register_and_login


@pytest.mark.asyncio
async def test_register_login_and_authenticated_request_round_trip(asgi_client: httpx.AsyncClient):
    token = await register_and_login(asgi_client, "http-roundtrip@example.com")

    me_response = await asgi_client.get("/api/v1/auth/me", headers=auth_headers(token))

    assert me_response.status_code == 200
    assert me_response.json()["email"] == "http-roundtrip@example.com"


@pytest.mark.asyncio
async def test_request_without_token_is_rejected(asgi_client: httpx.AsyncClient):
    response = await asgi_client.get("/api/v1/auth/me")

    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_wrong_password_is_rejected_with_422_not_a_crash(asgi_client: httpx.AsyncClient):
    """A6: a tela mostrava JSON cru em erro de validação — aqui o que
    importa é que uma falha de autenticação pela API real nunca vira 500."""
    await register_and_login(asgi_client, "http-wrongpass@example.com")

    response = await asgi_client.post(
        "/api/v1/auth/login", json={"email": "http-wrongpass@example.com", "password": "senha-errada-123"}
    )

    assert response.status_code in (401, 422)
    assert "senha-errada-123" not in response.text


@pytest.mark.asyncio
async def test_register_rate_limit_is_scoped_per_ip(asgi_client_factory):
    """A10/D1: o limite de 10 cadastros/hora é por IP — provar isto exige
    duas conexões ASGI com IPs sintéticos DIFERENTES (ver
    asgi_client_factory em conftest.py); um cliente estourando o próprio
    limite não pode afetar o outro."""
    client_a = asgi_client_factory()
    client_b = asgi_client_factory()

    for i in range(10):
        response = await client_a.post(
            "/api/v1/auth/register",
            json={
                "email": f"rate-limit-a-{i}@example.com",
                "password": "Senha-Forte-123!",
                "name": "A",
                "terms_version": "v1",
            },
        )
        assert response.status_code == 201, response.text

    blocked_response = await client_a.post(
        "/api/v1/auth/register",
        json={"email": "rate-limit-a-11@example.com", "password": "Senha-Forte-123!", "name": "A", "terms_version": "v1"},
    )
    assert blocked_response.status_code == 429

    still_allowed_response = await client_b.post(
        "/api/v1/auth/register",
        json={"email": "rate-limit-b-1@example.com", "password": "Senha-Forte-123!", "name": "B", "terms_version": "v1"},
    )
    assert still_allowed_response.status_code == 201
