"""A2 — operações concorrentes não podem perder nem duplicar dinheiro.

Usa conexões INDEPENDENTES de verdade (como test_rls_enforcement.py), uma por
tentativa, disparadas com `asyncio.gather` — um único `db_session` (uma
conexão/transação só) não reproduziria a corrida real entre requisições
HTTP concorrentes, cada uma com sua própria conexão do pool."""

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.errors import ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.cards.service import CardService
from app.modules.identity.service import IdentityService
from app.modules.obligations.service import ObligationService
from app.modules.payments.domain import PaymentTargetType
from app.modules.payments.service import AllocationInput, PaymentService
from app.modules.planning.service import PlanningService

_PASSWORD = "s3nha-forte"


async def _attempt(engine: AsyncEngine, coro_factory):
    """Roda `coro_factory(session)` numa sessão própria, commitando em caso
    de sucesso e revertendo em caso de erro — cada chamada é o equivalente
    de uma requisição HTTP independente (sua própria conexão/transação)."""
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as session:
        try:
            await coro_factory(session)
            await session.commit()
            return "ok"
        except ValidationAppError:
            await session.rollback()
            return "rejected"


@pytest.mark.asyncio
async def test_concurrent_payments_of_the_same_obligation_only_one_succeeds(engine: AsyncEngine):
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as setup:
        identity = IdentityService(setup)
        user = await identity.register("corrida-obrigacao@example.com", _PASSWORD, "Teste")
        ledger = LedgerService(setup)
        wallet = [a for a in await ledger.list_accounts(user.id) if a.name == "Carteira"][0]
        expense = [a for a in await ledger.list_accounts(user.id) if a.name == "Despesas"][0]
        liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
        obligations = ObligationService(setup)
        obligation = await obligations.create_obligation(
            user.id, "Aluguel", Decimal("100.00"), date(2026, 12, 1), expense.id, liability.id
        )
        await setup.commit()

    async def pay(session: AsyncSession) -> None:
        await PaymentService(session).register_payment(
            user.id, "Pagamento", date(2026, 12, 1), wallet.id,
            [AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("100.00"))],
        )

    results = await asyncio.gather(*[_attempt(engine, pay) for _ in range(5)])

    assert results.count("ok") == 1, f"esperava exatamente 1 pagamento aceito, obtive: {results}"
    assert results.count("rejected") == 4

    async with session_factory() as check:
        balance = await LedgerService(check).get_balance(user.id, liability.id)
        # Só UM pagamento de R$100 deve ter sido aplicado contra o passivo
        # de R$100 reconhecido na criação da obrigação — saldo zerado, não
        # negativo (o que aconteceria se mais de um pagamento passasse).
        assert balance == Decimal("0.00")


@pytest.mark.asyncio
async def test_concurrent_contributions_to_the_same_goal_all_apply(engine: AsyncEngine):
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as setup:
        identity = IdentityService(setup)
        user = await identity.register("corrida-meta@example.com", _PASSWORD, "Teste")
        planning = PlanningService(setup)
        goal = await planning.create_goal(user.id, "Viagem", Decimal("1000.00"))
        await setup.commit()

    async def contribute(session: AsyncSession) -> None:
        await PlanningService(session).add_contribution(user.id, goal.id, Decimal("10.00"), date(2026, 12, 1))

    results = await asyncio.gather(*[_attempt(engine, contribute) for _ in range(8)])
    assert results.count("ok") == 8, f"esperava os 8 aportes aceitos, obtive: {results}"

    async with session_factory() as check:
        refreshed = await PlanningService(check).get_goal(user.id, goal.id)
        # Sem a trava (A2), aportes concorrentes se perdiam (last-write-wins
        # num `current_amount += amount` sem FOR UPDATE) — o total ficava
        # bem abaixo de 8 x R$10.
        assert refreshed.current_amount == Decimal("80.00")


@pytest.mark.asyncio
async def test_concurrent_purchases_never_exceed_the_credit_limit(engine: AsyncEngine):
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as setup:
        identity = IdentityService(setup)
        user = await identity.register("corrida-cartao@example.com", _PASSWORD, "Teste")
        ledger = LedgerService(setup)
        expense = [a for a in await ledger.list_accounts(user.id) if a.name == "Despesas"][0]
        liability = await ledger.create_account(user.id, "Fatura do cartão", AccountType.LIABILITY)
        cards = CardService(setup)
        card = await cards.create_card(user.id, "Cartão", Decimal("100.00"), 10, 18, liability.id)
        await setup.commit()

    async def purchase(session: AsyncSession) -> None:
        await CardService(session).register_purchase(
            user.id, card.id, "Compra", date(2026, 12, 1), Decimal("100.00"), expense.id
        )

    results = await asyncio.gather(*[_attempt(engine, purchase) for _ in range(5)])
    assert results.count("ok") == 1, f"esperava exatamente 1 compra aceita, obtive: {results}"
    assert results.count("rejected") == 4

    async with session_factory() as check:
        remaining = await CardService(check).available_limit(user.id, card.id)
        assert remaining == Decimal("0.00")


@pytest.mark.asyncio
async def test_payment_rejects_the_same_target_allocated_twice_in_one_request(db_session: AsyncSession):
    identity = IdentityService(db_session)
    user = await identity.register("alvo-repetido@example.com", _PASSWORD, "Teste")
    ledger = LedgerService(db_session)
    wallet = [a for a in await ledger.list_accounts(user.id) if a.name == "Carteira"][0]
    expense = [a for a in await ledger.list_accounts(user.id) if a.name == "Despesas"][0]
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    obligations = ObligationService(db_session)
    obligation = await obligations.create_obligation(
        user.id, "Aluguel", Decimal("100.00"), date(2026, 12, 1), expense.id, liability.id
    )

    with pytest.raises(ValidationAppError):
        await PaymentService(db_session).register_payment(
            user.id, "Pagamento duplo", date(2026, 12, 1), wallet.id,
            [
                AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("50.00")),
                AllocationInput(PaymentTargetType.OBLIGATION, obligation.id, Decimal("50.00")),
            ],
        )

    assert await ledger.get_balance(user.id, liability.id) == Decimal("100.00")
