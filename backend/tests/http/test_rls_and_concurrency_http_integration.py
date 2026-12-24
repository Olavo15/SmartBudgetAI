"""D1: dois cenários que só fazem sentido pela camada HTTP completa:

1. Isolamento de RLS "de fora", com dois usuários reais, dois tokens
   reais e duas conexões autenticando como a role restrita — não a role
   dona das tabelas (ver test_rls_enforcement.py, que prova RLS no nível
   do banco mas sem passar pela API).
2. A2 (concorrência real): requisições HTTP paralelas de verdade
   (asyncio.gather sobre o mesmo cliente ASGI), cada uma com sua PRÓPRIA
   sessão/transação — reproduz a corrida de verdade, não duas chamadas
   sequenciais na mesma sessão."""

import asyncio
from collections import Counter

import httpx
import pytest

from tests.http_helpers import auth_headers, get_account_id_by_name, register_and_login


@pytest.mark.asyncio
async def test_user_cannot_read_another_users_account_via_http(asgi_client_factory):
    client_a = asgi_client_factory()
    client_b = asgi_client_factory()

    token_a = await register_and_login(client_a, "http-rls-a@example.com")
    account_a_id = await get_account_id_by_name(client_a, token_a, "Carteira")

    token_b = await register_and_login(client_b, "http-rls-b@example.com")

    # B usando a PRÓPRIA sessão, autenticado como B, pedindo o saldo da
    # conta de A pelo id: RLS filtra a linha antes de qualquer checagem de
    # posse da aplicação rodar — "não encontrada", não "não autorizada".
    response = await client_b.get(f"/api/v1/accounts/{account_a_id}/balance", headers=auth_headers(token_b))
    assert response.status_code == 404

    # A, na própria sessão, continua enxergando a própria conta normalmente.
    own_response = await client_a.get(f"/api/v1/accounts/{account_a_id}/balance", headers=auth_headers(token_a))
    assert own_response.status_code == 200


@pytest.mark.asyncio
async def test_user_b_transactions_never_include_user_a_data_via_http(asgi_client_factory):
    client_a = asgi_client_factory()
    client_b = asgi_client_factory()

    token_a = await register_and_login(client_a, "http-rls-tx-a@example.com")
    wallet_a = await get_account_id_by_name(client_a, token_a, "Carteira")
    expense_a = await get_account_id_by_name(client_a, token_a, "Despesas")
    await client_a.post(
        "/api/v1/transactions/expenses",
        json={
            "description": "Gasto secreto de A",
            "occurred_on": "2026-12-20",
            "amount": "999.00",
            "from_account_id": wallet_a,
            "expense_account_id": expense_a,
        },
        headers=auth_headers(token_a),
    )

    token_b = await register_and_login(client_b, "http-rls-tx-b@example.com")
    response = await client_b.get("/api/v1/transactions", headers=auth_headers(token_b))

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_concurrent_payments_for_the_same_obligation_only_one_is_accepted_via_http(asgi_client: httpx.AsyncClient):
    """Regressão A2: 5 pagamentos paralelos de R$ 100 na MESMA obrigação —
    só 1 pode ser aceito (a obrigação já está paga depois do primeiro)."""
    token = await register_and_login(asgi_client, "http-concurrency-a2@example.com")
    headers = auth_headers(token)
    cash_id = await get_account_id_by_name(asgi_client, token, "Carteira")
    expense_id = await get_account_id_by_name(asgi_client, token, "Despesas")
    liability_id = await get_account_id_by_name(asgi_client, token, "Contas a pagar")

    obligation_response = await asgi_client.post(
        "/api/v1/obligations",
        json={
            "name": "Conta concorrente HTTP",
            "amount": "100.00",
            "due_date": "2026-12-30",
            "expense_account_id": expense_id,
            "liability_account_id": liability_id,
        },
        headers=headers,
    )
    assert obligation_response.status_code == 201, obligation_response.text
    obligation_id = obligation_response.json()["id"]

    async def _attempt_payment() -> int:
        response = await asgi_client.post(
            "/api/v1/payments",
            json={
                "description": "Pagamento concorrente",
                "paid_on": "2026-12-30",
                "source_account_id": cash_id,
                "allocations": [{"target_type": "obligation", "target_id": obligation_id, "amount": "100.00"}],
            },
            headers=headers,
        )
        return response.status_code

    results = await asyncio.gather(*[_attempt_payment() for _ in range(5)])
    counts = Counter(results)

    assert counts[201] == 1, f"Esperado exatamente 1 pagamento aceito, obtido: {dict(counts)}"

    balance_response = await asgi_client.get(f"/api/v1/accounts/{cash_id}/balance", headers=headers)
    assert balance_response.json()["balance"] == "-100.00"
