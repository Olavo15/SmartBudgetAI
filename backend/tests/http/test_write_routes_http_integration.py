"""D1: pelo menos uma rota de ESCRITA por módulo, batendo na API por HTTP
de verdade (ASGI) e autenticando como a role restrita por RLS — não só o
service chamado direto com `db_session` (role dona das tabelas, sem RLS).
Prova que cada rota: resolve a dependência de autenticação real, valida o
payload na borda (Pydantic), comita de verdade e devolve um corpo que uma
leitura subsequente confirma."""

from datetime import date, timedelta

import httpx
import pytest

from tests.http_helpers import auth_headers, get_account_id_by_name, register_and_login


async def _register(client: httpx.AsyncClient, email: str) -> tuple[str, dict[str, str]]:
    token = await register_and_login(client, email)
    return token, auth_headers(token)


@pytest.mark.asyncio
async def test_create_account_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-accounts@example.com")

    response = await asgi_client.post(
        "/api/v1/accounts", json={"name": "Poupança HTTP", "type": "asset"}, headers=headers
    )
    assert response.status_code == 201, response.text

    list_response = await asgi_client.get("/api/v1/accounts", headers=headers)
    assert any(a["name"] == "Poupança HTTP" for a in list_response.json())


@pytest.mark.asyncio
async def test_record_expense_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-transactions@example.com")
    wallet_id = await get_account_id_by_name(asgi_client, _token, "Carteira")
    expense_id = await get_account_id_by_name(asgi_client, _token, "Despesas")

    response = await asgi_client.post(
        "/api/v1/transactions/expenses",
        json={
            "description": "Mercado via HTTP",
            "occurred_on": "2026-12-20",
            "amount": "150.00",
            "from_account_id": wallet_id,
            "expense_account_id": expense_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text

    list_response = await asgi_client.get("/api/v1/transactions", headers=headers)
    assert any(t["description"] == "Mercado via HTTP" for t in list_response.json())


@pytest.mark.asyncio
async def test_create_card_and_purchase_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-cards@example.com")
    liability_id = await get_account_id_by_name(asgi_client, _token, "Contas a pagar")
    expense_id = await get_account_id_by_name(asgi_client, _token, "Despesas")

    card_response = await asgi_client.post(
        "/api/v1/cards",
        json={"name": "Nubank HTTP", "credit_limit": "5000.00", "closing_day": 10, "due_day": 18, "liability_account_id": liability_id},
        headers=headers,
    )
    assert card_response.status_code == 201, card_response.text
    card_id = card_response.json()["id"]

    purchase_response = await asgi_client.post(
        f"/api/v1/cards/{card_id}/purchases",
        json={
            "description": "Compra HTTP",
            "purchase_date": "2026-12-20",
            "total_amount": "200.00",
            "expense_account_id": expense_id,
        },
        headers=headers,
    )
    assert purchase_response.status_code == 201, purchase_response.text

    limit_response = await asgi_client.get(f"/api/v1/cards/{card_id}/available-limit", headers=headers)
    assert limit_response.json()["available_limit"] == "4800.00"


@pytest.mark.asyncio
async def test_create_debt_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-debts@example.com")
    cash_id = await get_account_id_by_name(asgi_client, _token, "Carteira")
    liability_id = await get_account_id_by_name(asgi_client, _token, "Contas a pagar")

    response = await asgi_client.post(
        "/api/v1/debts",
        json={
            "name": "Empréstimo HTTP",
            "principal_amount": "1000.00",
            "number_of_installments": 10,
            "first_due_date": "2027-01-10",
            "cash_account_id": cash_id,
            "liability_account_id": liability_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text

    installments_response = await asgi_client.get(f"/api/v1/debts/{response.json()['id']}/installments", headers=headers)
    assert len(installments_response.json()) == 10


@pytest.mark.asyncio
async def test_create_obligation_and_pay_it_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-obligations@example.com")
    cash_id = await get_account_id_by_name(asgi_client, _token, "Carteira")
    expense_id = await get_account_id_by_name(asgi_client, _token, "Despesas")
    liability_id = await get_account_id_by_name(asgi_client, _token, "Contas a pagar")

    obligation_response = await asgi_client.post(
        "/api/v1/obligations",
        json={
            "name": "Aluguel HTTP",
            "amount": "1200.00",
            "due_date": "2026-12-30",
            "expense_account_id": expense_id,
            "liability_account_id": liability_id,
        },
        headers=headers,
    )
    assert obligation_response.status_code == 201, obligation_response.text
    obligation_id = obligation_response.json()["id"]

    payment_response = await asgi_client.post(
        "/api/v1/payments",
        json={
            "description": "Pagamento do aluguel HTTP",
            "paid_on": "2026-12-30",
            "source_account_id": cash_id,
            "allocations": [{"target_type": "obligation", "target_id": obligation_id, "amount": "1200.00"}],
        },
        headers=headers,
    )
    assert payment_response.status_code == 201, payment_response.text

    obligations_response = await asgi_client.get("/api/v1/obligations", headers=headers)
    paid = next(o for o in obligations_response.json() if o["id"] == obligation_id)
    assert paid["status"] == "paid"


@pytest.mark.asyncio
async def test_set_budget_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-planning-budget@example.com")
    categories_response = await asgi_client.get("/api/v1/categories", headers=headers)
    category_id = categories_response.json()[0]["id"]

    response = await asgi_client.post(
        "/api/v1/planning/budgets",
        json={"category_id": category_id, "month": "2026-12-01", "budgeted_amount": "500.00"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    assert any(c["category_id"] == category_id for c in response.json()["categories"])


@pytest.mark.asyncio
async def test_create_goal_and_contribute_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-planning-goal@example.com")

    goal_response = await asgi_client.post(
        "/api/v1/planning/goals",
        json={"name": "Viagem HTTP", "target_amount": "3000.00", "target_date": "2027-06-01"},
        headers=headers,
    )
    assert goal_response.status_code == 201, goal_response.text
    goal_id = goal_response.json()["id"]

    contribution_response = await asgi_client.post(
        f"/api/v1/planning/goals/{goal_id}/contributions",
        json={"amount": "100.00", "contributed_on": str(date.today())},
        headers=headers,
    )
    assert contribution_response.status_code == 201, contribution_response.text
    assert contribution_response.json()["current_amount"] == "100.00"


@pytest.mark.asyncio
async def test_update_notification_preferences_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-notifications@example.com")

    response = await asgi_client.put(
        "/api/v1/notifications/preferences",
        json={"quiet_hours_start": 22, "quiet_hours_end": 7, "max_alerts_per_day": 3},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["quiet_hours_start"] == 22

    invalid_response = await asgi_client.put(
        "/api/v1/notifications/preferences", json={"quiet_hours_start": 99}, headers=headers
    )
    assert invalid_response.status_code == 422


@pytest.mark.asyncio
async def test_create_and_delete_memory_fact_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-memory@example.com")

    response = await asgi_client.post(
        "/api/v1/memory/facts", json={"kind": "preference", "key": "limite_alerta", "value": "500"}, headers=headers
    )
    assert response.status_code == 201, response.text
    fact_id = response.json()["id"]

    delete_response = await asgi_client.delete(f"/api/v1/memory/facts/{fact_id}", headers=headers)
    assert delete_response.status_code == 204

    list_response = await asgi_client.get("/api/v1/memory/facts", headers=headers)
    assert all(f["id"] != fact_id for f in list_response.json())


@pytest.mark.asyncio
async def test_submit_feedback_via_http(asgi_client: httpx.AsyncClient):
    _token, headers = await _register(asgi_client, "http-feedback@example.com")

    response = await asgi_client.post(
        "/api/v1/feedback",
        json={"subject_type": "prediction", "subject_key": "monthly-forecast", "rating": "helpful"},
        headers=headers,
    )
    assert response.status_code == 201, response.text


@pytest.mark.asyncio
async def test_suggest_category_via_http(asgi_client: httpx.AsyncClient):
    """Categorização não tem rota de escrita própria (o aprendizado
    acontece como efeito colateral de transactions/service.py) — cobre a
    leitura real (GET /categorization/suggest) pela mesma razão das
    demais: provar que resolve autenticação e RLS de verdade."""
    _token, headers = await _register(asgi_client, "http-categorization@example.com")

    response = await asgi_client.get(
        "/api/v1/categorization/suggest", params={"description": "uber centro"}, headers=headers
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_start_conversation_via_http(asgi_client: httpx.AsyncClient):
    """Envio de mensagem exige Ollama (ver require_ollama) — aqui só o
    início da conversa, que não chama o modelo."""
    _token, headers = await _register(asgi_client, "http-smartai@example.com")

    response = await asgi_client.post("/api/v1/ai/conversations", headers=headers)
    assert response.status_code == 201, response.text

    messages_response = await asgi_client.get(
        f"/api/v1/ai/conversations/{response.json()['id']}/messages", headers=headers
    )
    assert messages_response.json() == []


@pytest.mark.asyncio
async def test_delete_account_via_http(asgi_client: httpx.AsyncClient):
    """B13: exclusão de conta exige senha — a rota mais destrutiva do
    sistema, testada pela camada HTTP completa."""
    token, headers = await _register(asgi_client, "http-account-deletion@example.com")

    response = await asgi_client.request(
        "DELETE", "/api/v1/auth/me", json={"password": "Senha-Forte-123!"}, headers=headers
    )
    assert response.status_code == 204, response.text

    me_response = await asgi_client.get("/api/v1/auth/me", headers=headers)
    assert me_response.status_code in (401, 403)
