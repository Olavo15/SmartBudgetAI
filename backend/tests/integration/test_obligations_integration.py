from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.service import IdentityService
from app.modules.obligations.domain import RecurrenceFrequency
from app.modules.obligations.service import ObligationService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    expense = await ledger.create_account(user.id, "Aluguel", AccountType.EXPENSE)
    liability = await ledger.create_account(user.id, "Contas a pagar", AccountType.LIABILITY)
    return user, ledger, expense, liability


@pytest.mark.asyncio
async def test_create_obligation_accrues_expense_and_liability(db_session: AsyncSession):
    user, ledger, expense, liability = await _setup(db_session, "obrig-a@example.com")
    obligations = ObligationService(db_session)

    await obligations.create_obligation(
        user.id, "Aluguel de novembro", Decimal("1500.00"), date(2026, 11, 30), expense.id, liability.id
    )

    assert await ledger.get_balance(user.id, expense.id) == Decimal("1500.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("1500.00")


@pytest.mark.asyncio
async def test_cancel_obligation_reverses_the_accrual(db_session: AsyncSession):
    user, ledger, expense, liability = await _setup(db_session, "obrig-b@example.com")
    obligations = ObligationService(db_session)

    obligation = await obligations.create_obligation(
        user.id, "Assinatura cancelada", Decimal("50.00"), date(2026, 11, 30), expense.id, liability.id
    )
    await obligations.cancel(user.id, obligation.id)

    assert await ledger.get_balance(user.id, expense.id) == Decimal("0.00")
    assert await ledger.get_balance(user.id, liability.id) == Decimal("0.00")


@pytest.mark.asyncio
async def test_generate_occurrences_is_idempotent(db_session: AsyncSession):
    user, ledger, expense, liability = await _setup(db_session, "obrig-c@example.com")
    obligations = ObligationService(db_session)

    rule = await obligations.create_rule(
        user.id,
        "Internet",
        Decimal("120.00"),
        RecurrenceFrequency.MONTHLY,
        date(2026, 1, 10),
        expense.id,
        liability.id,
    )

    first_run = await obligations.generate_occurrences(user.id, rule.id, up_to=date(2026, 3, 10))
    second_run = await obligations.generate_occurrences(user.id, rule.id, up_to=date(2026, 3, 10))

    assert len(first_run) == 3
    assert second_run == []
    assert await ledger.get_balance(user.id, liability.id) == Decimal("360.00")


@pytest.mark.asyncio
async def test_generate_occurrences_only_creates_new_dates_on_extended_horizon(db_session: AsyncSession):
    user, ledger, expense, liability = await _setup(db_session, "obrig-d@example.com")
    obligations = ObligationService(db_session)

    rule = await obligations.create_rule(
        user.id,
        "Streaming",
        Decimal("40.00"),
        RecurrenceFrequency.MONTHLY,
        date(2026, 1, 5),
        expense.id,
        liability.id,
    )

    await obligations.generate_occurrences(user.id, rule.id, up_to=date(2026, 2, 5))
    extended = await obligations.generate_occurrences(user.id, rule.id, up_to=date(2026, 4, 5))

    assert [o.due_date for o in extended] == [date(2026, 3, 5), date(2026, 4, 5)]


@pytest.mark.asyncio
async def test_generate_due_occurrences_for_user_covers_every_rule(db_session: AsyncSession):
    """Regressão B11: o job diário (ver app/scheduler.py) gera as ocorrências
    de TODAS as regras recorrentes do usuário de uma vez, não só de uma."""
    user, ledger, expense, liability = await _setup(db_session, "obrig-e@example.com")
    obligations = ObligationService(db_session)

    internet = await obligations.create_rule(
        user.id, "Internet", Decimal("120.00"), RecurrenceFrequency.MONTHLY, date(2026, 1, 10), expense.id, liability.id
    )
    streaming = await obligations.create_rule(
        user.id, "Streaming", Decimal("40.00"), RecurrenceFrequency.MONTHLY, date(2026, 1, 5), expense.id, liability.id
    )

    created = await obligations.generate_due_occurrences_for_user(user.id, up_to=date(2026, 1, 31))

    created_rule_ids = {o.recurring_rule_id for o in created}
    assert created_rule_ids == {internet.id, streaming.id}
    assert await ledger.get_balance(user.id, liability.id) == Decimal("160.00")

    # Idempotente, igual a generate_occurrences: rodar de novo pro mesmo
    # horizonte não duplica nada (é exatamente o que o cron faz todo dia).
    again = await obligations.generate_due_occurrences_for_user(user.id, up_to=date(2026, 1, 31))
    assert again == []


@pytest.mark.asyncio
async def test_create_rule_rejects_another_users_account(db_session: AsyncSession):
    """Regressão A1: uma regra recorrente não posta nada no razão até a
    primeira ocorrência ser gerada (ao contrário de create_obligation, que
    valida na hora via post_entry) — sem checar na criação, um usuário
    conseguia apontar a regra para a conta de outro (201 aceito)."""
    user, ledger, expense, liability = await _setup(db_session, "obrig-f@example.com")
    intruder, intruder_ledger, _, _ = await _setup(db_session, "obrig-f-intruso@example.com")
    obligations = ObligationService(db_session)

    intruder_expense = [a for a in await intruder_ledger.list_accounts(intruder.id)][0]

    with pytest.raises(ForbiddenError):
        await obligations.create_rule(
            user.id,
            "Internet",
            Decimal("100.00"),
            RecurrenceFrequency.MONTHLY,
            date(2026, 1, 10),
            intruder_expense.id,
            liability.id,
        )
