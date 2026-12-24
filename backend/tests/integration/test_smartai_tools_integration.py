from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.debts.service import DebtService
from app.modules.identity.service import IdentityService
from app.modules.obligations.service import ObligationService
from app.modules.planning.service import PlanningService
from app.modules.smartai.tools import execute_tool
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _make_user(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    return await identity.register(email, "s3nha-forte", "Teste")


@pytest.mark.asyncio
async def test_consultar_saldos_returns_only_asset_and_liability_accounts(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-a@example.com")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    await ledger.create_account(user.id, "Salário", AccountType.INCOME)

    result = await execute_tool("consultar_saldos", {}, user.id, db_session)

    names = [c["nome"] for c in result["contas"]]
    assert "Carteira" in names
    assert "Salário" not in names
    assert result["contas"][names.index("Carteira")]["saldo"] == "0"


@pytest.mark.asyncio
async def test_consultar_despesas_mes_aggregates_by_category(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-b@example.com")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Mercado", CategoryKind.EXPENSE)

    today = date.today()
    await transactions.record_expense(
        user.id, "Compra", today, Decimal("150.00"), wallet.id, expense_account.id, category.id
    )

    result = await execute_tool("consultar_despesas_mes", {}, user.id, db_session)

    assert result["total_despesas"] == "150.00"
    assert result["por_categoria"][0]["categoria"] == "Mercado"
    assert result["por_categoria"][0]["valor"] == "150.00"


@pytest.mark.asyncio
async def test_consultar_dividas_reports_outstanding_balance(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-c@example.com")
    ledger = LedgerService(db_session)
    cash = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    liability = await ledger.create_account(user.id, "Empréstimo", AccountType.LIABILITY)
    debts = DebtService(db_session)
    await debts.create_debt(user.id, "Empréstimo pessoal", Decimal("1000.00"), 2, today_plus(0), cash.id, liability.id)

    result = await execute_tool("consultar_dividas", {}, user.id, db_session)

    assert len(result["dividas"]) == 1
    assert result["dividas"][0]["nome"] == "Empréstimo pessoal"
    assert result["dividas"][0]["saldo_devedor"] == "1000.00"
    assert result["dividas"][0]["parcelas_totais"] == 2


@pytest.mark.asyncio
async def test_consultar_proximos_vencimentos_lists_upcoming_obligation(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-d@example.com")
    ledger = LedgerService(db_session)
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    obligations = ObligationService(db_session)
    await obligations.create_obligation(user.id, "Aluguel", Decimal("1200.00"), today_plus(3), expense.id, liability.id)

    result = await execute_tool("consultar_proximos_vencimentos", {}, user.id, db_session)

    names = [item["nome"] for item in result["proximos_vencimentos"]]
    assert "Aluguel" in names


@pytest.mark.asyncio
async def test_consultar_orcamento_mes_reflects_budget(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-e@example.com")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    category = await transactions.create_category(user.id, "Lazer", CategoryKind.EXPENSE)
    planning = PlanningService(db_session)
    await planning.set_budget(user.id, category.id, date.today(), Decimal("400.00"))

    result = await execute_tool("consultar_orcamento_mes", {}, user.id, db_session)

    assert result["orcado"] == "400.00"
    assert result["categorias"][0]["categoria"] == "Lazer"


@pytest.mark.asyncio
async def test_execute_unknown_tool_returns_error_payload(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-f@example.com")
    result = await execute_tool("ferramenta_inexistente", {}, user.id, db_session)
    assert "erro" in result


@pytest.mark.asyncio
async def test_execute_tool_ignores_unexpected_arguments(db_session: AsyncSession):
    user = await _make_user(db_session, "tool-g@example.com")
    result = await execute_tool("consultar_saldos", {"nome_conta": "qualquer coisa"}, user.id, db_session)
    assert "contas" in result


@pytest.mark.asyncio
async def test_execute_tool_failure_never_leaks_the_raw_exception_text(
    db_session: AsyncSession, monkeypatch
):
    """Regressão A14: o texto cru da exceção (pode conter nomes de
    tabela/coluna ou outro detalhe interno) não pode ir para o resultado da
    ferramenta — esse resultado é reenviado ao MODELO (ver orchestrator.py),
    que poderia repeti-lo de volta ao usuário."""
    from app.modules.smartai import tools as tools_module

    async def _boom_handler(user_id, session, **kwargs):
        raise RuntimeError("segredo-interno-da-constraint-xyz")

    monkeypatch.setitem(tools_module.TOOL_HANDLERS, "ferramenta_que_falha", _boom_handler)

    user = await _make_user(db_session, "tool-h@example.com")
    result = await execute_tool("ferramenta_que_falha", {}, user.id, db_session)

    assert "erro" in result
    assert "segredo-interno-da-constraint-xyz" not in result["erro"]


@pytest.mark.asyncio
async def test_execute_tool_failure_does_not_abort_the_transaction_for_later_calls(
    db_session: AsyncSession, monkeypatch
):
    """Regressão A14: `begin_nested()` (SAVEPOINT) isola a falha de UMA
    ferramenta — sem isso, um erro de banco (ex.: violação de constraint)
    deixava a transação inteira "abortada" no Postgres, e toda consulta
    seguinte na mesma transação (a próxima ferramenta, ou salvar a
    resposta do assistente ao final) também falhava em cascata."""
    from app.modules.identity.models import User
    from app.modules.smartai import tools as tools_module

    async def _boom_handler(user_id, session, **kwargs):
        # Provoca um erro de BANCO de verdade (violação de índice único),
        # não só uma exceção Python — é isso que deixa a transação crua
        # "abortada" no Postgres sem um SAVEPOINT para isolar o dano.
        session.add(User(email="duplicado@example.com", name="Um", password_hash="x"))
        await session.flush()
        session.add(User(email="duplicado@example.com", name="Dois", password_hash="x"))
        await session.flush()

    monkeypatch.setitem(tools_module.TOOL_HANDLERS, "ferramenta_que_quebra_o_banco", _boom_handler)

    user = await _make_user(db_session, "tool-i@example.com")
    await LedgerService(db_session).create_account(user.id, "Carteira", AccountType.ASSET)

    failing_result = await execute_tool("ferramenta_que_quebra_o_banco", {}, user.id, db_session)
    assert "erro" in failing_result

    # Sem a SAVEPOINT, esta chamada seguinte, na MESMA sessão/transação,
    # quebraria com "current transaction is aborted" — um erro do Postgres,
    # não da ferramenta em si.
    recovery_result = await execute_tool("consultar_saldos", {}, user.id, db_session)
    assert "contas" in recovery_result


def today_plus(days: int) -> date:
    from datetime import timedelta

    return date.today() + timedelta(days=days)
