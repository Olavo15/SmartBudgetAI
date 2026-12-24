from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.models import JournalEntry
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.identity.service import IdentityService


async def _make_user(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    return await identity.register(email, "s3nha-forte", "Teste")


@pytest.mark.asyncio
async def test_balanced_entry_updates_both_account_balances(db_session: AsyncSession):
    user = await _make_user(db_session, "fausto@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    salary = await ledger.create_account(user.id, "Salário", AccountType.INCOME)

    await ledger.post_entry(
        user.id,
        "Recebimento de salário",
        occurred_on=date(2026, 11, 29),
        lines=[
            PostedLine(wallet.id, Decimal("3000.00")),
            PostedLine(salary.id, Decimal("-3000.00")),
        ],
    )

    assert await ledger.get_balance(user.id, wallet.id) == Decimal("3000.00")
    assert await ledger.get_balance(user.id, salary.id) == Decimal("3000.00")


@pytest.mark.asyncio
async def test_unbalanced_entry_is_rejected_and_not_persisted(db_session: AsyncSession):
    user = await _make_user(db_session, "gustavo@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    salary = await ledger.create_account(user.id, "Salário", AccountType.INCOME)

    with pytest.raises(ValidationAppError):
        await ledger.post_entry(
            user.id,
            "Lançamento inválido",
            occurred_on=date(2026, 11, 29),
            lines=[
                PostedLine(wallet.id, Decimal("100.00")),
                PostedLine(salary.id, Decimal("-50.00")),
            ],
        )

    result = await db_session.execute(select(JournalEntry).where(JournalEntry.user_id == user.id))
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_cannot_post_entry_against_another_users_account(db_session: AsyncSession):
    owner = await _make_user(db_session, "helena@example.com")
    intruder = await _make_user(db_session, "igor@example.com")
    ledger = LedgerService(db_session)

    owner_account = await ledger.create_account(owner.id, "Carteira", AccountType.ASSET)
    intruder_account = await ledger.create_account(intruder.id, "Carteira", AccountType.ASSET)

    with pytest.raises(ForbiddenError):
        await ledger.post_entry(
            intruder.id,
            "Tentativa indevida",
            occurred_on=date(2026, 11, 29),
            lines=[
                PostedLine(owner_account.id, Decimal("10.00")),
                PostedLine(intruder_account.id, Decimal("-10.00")),
            ],
        )


@pytest.mark.asyncio
async def test_reversal_nets_balance_back_to_zero(db_session: AsyncSession):
    user = await _make_user(db_session, "julia@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)

    entry = await ledger.post_entry(
        user.id,
        "Compra no mercado",
        occurred_on=date(2026, 11, 29),
        lines=[
            PostedLine(expense.id, Decimal("150.00")),
            PostedLine(wallet.id, Decimal("-150.00")),
        ],
    )

    await ledger.reverse_entry(user.id, entry.id)

    assert await ledger.get_balance(user.id, wallet.id) == Decimal("0.00")
    assert await ledger.get_balance(user.id, expense.id) == Decimal("0.00")


@pytest.mark.asyncio
async def test_reversing_the_same_entry_twice_is_rejected(db_session: AsyncSession):
    """Regressão A19: sem essa checagem, estornar o MESMO lançamento duas
    vezes gravava dois lançamentos de estorno — a segunda chamada dobrava
    o efeito do estorno no razão em vez de falhar."""
    user = await _make_user(db_session, "julia-duplo@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)
    entry = await ledger.post_entry(
        user.id,
        "Compra no mercado",
        occurred_on=date(2026, 11, 29),
        lines=[PostedLine(expense.id, Decimal("150.00")), PostedLine(wallet.id, Decimal("-150.00"))],
    )

    await ledger.reverse_entry(user.id, entry.id)

    with pytest.raises(ConflictError):
        await ledger.reverse_entry(user.id, entry.id)

    # Só estornou uma vez — o saldo zera, não fica positivo em dobro.
    assert await ledger.get_balance(user.id, wallet.id) == Decimal("0.00")


@pytest.mark.asyncio
async def test_generic_reverse_entry_rejects_entries_owned_by_another_module(db_session: AsyncSession):
    """Regressão A19: um lançamento de compra de cartão (ou obrigação,
    pagamento, transação) tem seu próprio fluxo de estorno, que também
    atualiza o estado do módulo dono (ex.: CardPurchase.is_reversed) — a
    rota genérica de /ledger/entries não pode estornar esses lançamentos
    por fora, senão o razão e o estado do módulo ficam dessincronizados."""
    from app.modules.cards.service import CardService

    user = await _make_user(db_session, "julia-cartao@example.com")
    ledger = LedgerService(db_session)
    cards = CardService(db_session)
    liability = await ledger.create_account(user.id, "Cartão Nubank", AccountType.LIABILITY)
    expense = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)
    card = await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id
    )
    purchase = await cards.register_purchase(
        user.id, card.id, "Compra no mercado", date(2026, 11, 20), Decimal("100.00"), expense.id
    )

    with pytest.raises(ValidationAppError):
        await ledger.reverse_entry(user.id, purchase.journal_entry_id)

    # A compra continua ativa — a tentativa indevida não teve efeito algum.
    assert await ledger.get_balance(user.id, expense.id) == Decimal("100.00")

    # O fluxo de estorno PRÓPRIO do cartão continua funcionando normalmente.
    await cards.reverse_purchase(user.id, purchase.id)
    assert await ledger.get_balance(user.id, expense.id) == Decimal("0.00")


@pytest.mark.asyncio
async def test_decimal_precision_is_preserved_across_persistence(db_session: AsyncSession):
    user = await _make_user(db_session, "karen@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense = await ledger.create_account(user.id, "Assinaturas", AccountType.EXPENSE)

    await ledger.post_entry(
        user.id,
        "Assinatura",
        occurred_on=date(2026, 11, 29),
        lines=[
            PostedLine(expense.id, Decimal("19.99")),
            PostedLine(wallet.id, Decimal("-19.99")),
        ],
    )

    balance = await ledger.get_balance(user.id, wallet.id)
    assert balance == Decimal("-19.99")
    assert isinstance(balance, Decimal)


@pytest.mark.asyncio
async def test_update_account_renames_and_toggles_active(db_session: AsyncSession):
    user = await _make_user(db_session, "laura@example.com")
    ledger = LedgerService(db_session)
    account = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)

    updated = await ledger.update_account(user.id, account.id, name="Carteira principal")
    assert updated.name == "Carteira principal"
    assert updated.is_active is True

    archived = await ledger.update_account(user.id, account.id, is_active=False)
    assert archived.is_active is False
    assert archived.name == "Carteira principal"


@pytest.mark.asyncio
async def test_delete_account_without_history_succeeds(db_session: AsyncSession):
    user = await _make_user(db_session, "marcelo@example.com")
    ledger = LedgerService(db_session)
    account = await ledger.create_account(user.id, "Conta nunca usada", AccountType.ASSET)

    await ledger.delete_account(user.id, account.id)

    with pytest.raises(NotFoundError):
        await ledger.get_account(user.id, account.id)


@pytest.mark.asyncio
async def test_delete_account_with_history_is_blocked(db_session: AsyncSession):
    user = await _make_user(db_session, "nadia@example.com")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    salary = await ledger.create_account(user.id, "Salário", AccountType.INCOME)

    await ledger.post_entry(
        user.id,
        "Recebimento",
        occurred_on=date(2026, 11, 29),
        lines=[PostedLine(wallet.id, Decimal("100.00")), PostedLine(salary.id, Decimal("-100.00"))],
    )

    with pytest.raises(ConflictError):
        await ledger.delete_account(user.id, wallet.id)

    # A conta continua existindo e utilizável depois da tentativa de exclusão.
    assert (await ledger.get_account(user.id, wallet.id)).id == wallet.id


@pytest.mark.asyncio
async def test_delete_account_blocked_when_referenced_by_card_without_purchases(db_session: AsyncSession):
    """Rede de segurança: uma conta de passivo vinculada a um cartão não tem
    nenhum journal_line até a primeira compra, então o guard baseado em
    has_any_journal_line não a pegaria sozinho — a FK de credit_cards deve
    ser o que impede a exclusão, traduzida para um ConflictError legível."""
    from app.modules.cards.service import CardService

    user = await _make_user(db_session, "paula@example.com")
    ledger = LedgerService(db_session)
    cards = CardService(db_session)
    liability = await ledger.create_account(user.id, "Cartão Nubank", AccountType.LIABILITY)
    await cards.create_card(
        user.id, "Nubank", Decimal("1000.00"), closing_day=10, due_day=18, liability_account_id=liability.id
    )

    with pytest.raises(ConflictError):
        await ledger.delete_account(user.id, liability.id)

    assert (await ledger.get_account(user.id, liability.id)).id == liability.id


@pytest.mark.asyncio
async def test_update_account_rejects_other_users_account(db_session: AsyncSession):
    owner = await _make_user(db_session, "otavio@example.com")
    intruder = await _make_user(db_session, "otavio-intruso@example.com")
    ledger = LedgerService(db_session)
    account = await ledger.create_account(owner.id, "Carteira", AccountType.ASSET)

    with pytest.raises(ForbiddenError):
        await ledger.update_account(intruder.id, account.id, name="Invasão")


@pytest.mark.asyncio
async def test_initial_balance_on_asset_account_increases_its_balance(db_session: AsyncSession):
    """Regressão B10 (ponto 3): "Quanto você tem hoje?" precisa lançar o
    saldo informado contra uma conta de patrimônio, não deixar a conta
    nascer zerada."""
    user = await _make_user(db_session, "quinta-inicial@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(
        user.id, "Poupança", AccountType.ASSET, initial_balance=Decimal("500.00")
    )

    assert await ledger.get_balance(user.id, wallet.id) == Decimal("500.00")


@pytest.mark.asyncio
async def test_initial_balance_on_liability_account_increases_the_debt(db_session: AsyncSession):
    """Numa conta de passivo (ex.: "Empréstimo"), o saldo inicial representa
    quanto já se deve — precisa AUMENTAR o passivo, não diminuí-lo."""
    user = await _make_user(db_session, "rodrigo-divida@example.com")
    ledger = LedgerService(db_session)

    loan = await ledger.create_account(
        user.id, "Empréstimo", AccountType.LIABILITY, initial_balance=Decimal("1200.00")
    )

    assert await ledger.get_balance(user.id, loan.id) == Decimal("1200.00")


@pytest.mark.asyncio
async def test_initial_balance_is_offset_against_opening_balance_equity_account(db_session: AsyncSession):
    """O lançamento do saldo inicial precisa ficar balanceado (partidas
    dobradas) contra uma conta de patrimônio dedicada — sem isso, o
    patrimônio líquido total mudaria sozinho, sem nenhuma contrapartida."""
    user = await _make_user(db_session, "sandra-patrimonio@example.com")
    ledger = LedgerService(db_session)

    await ledger.create_account(user.id, "Carteira", AccountType.ASSET, initial_balance=Decimal("300.00"))

    accounts = await ledger.list_accounts(user.id)
    equity_accounts = [a for a in accounts if a.type == AccountType.EQUITY]
    assert len(equity_accounts) == 1
    assert equity_accounts[0].name == "Patrimônio inicial"
    assert await ledger.get_balance(user.id, equity_accounts[0].id) == Decimal("300.00")


@pytest.mark.asyncio
async def test_initial_balance_reuses_the_same_opening_balance_account_across_accounts(
    db_session: AsyncSession,
):
    """Duas contas novas com saldo inicial, no mesmo usuário, devem lançar
    contra a MESMA conta de patrimônio inicial — não uma nova por conta."""
    user = await _make_user(db_session, "tulio-duas-contas@example.com")
    ledger = LedgerService(db_session)

    await ledger.create_account(user.id, "Carteira", AccountType.ASSET, initial_balance=Decimal("100.00"))
    await ledger.create_account(user.id, "Poupança", AccountType.ASSET, initial_balance=Decimal("200.00"))

    accounts = await ledger.list_accounts(user.id)
    equity_accounts = [a for a in accounts if a.type == AccountType.EQUITY]
    assert len(equity_accounts) == 1
    assert await ledger.get_balance(user.id, equity_accounts[0].id) == Decimal("300.00")


@pytest.mark.asyncio
async def test_zero_or_missing_initial_balance_does_not_create_opening_balance_account(
    db_session: AsyncSession,
):
    user = await _make_user(db_session, "ulisses-sem-saldo@example.com")
    ledger = LedgerService(db_session)

    await ledger.create_account(user.id, "Carteira sem saldo", AccountType.ASSET)
    await ledger.create_account(user.id, "Outra sem saldo", AccountType.ASSET, initial_balance=Decimal("0"))

    accounts = await ledger.list_accounts(user.id)
    assert not any(a.type == AccountType.EQUITY for a in accounts)


@pytest.mark.asyncio
async def test_post_entry_rejects_currency_that_does_not_match_the_account(db_session: AsyncSession):
    """D5: uma conta em BRL aceitava despesa lançada em USD — patrimônio e
    despesas passavam a somar moedas diferentes como se fossem a mesma
    unidade."""
    user = await _make_user(db_session, "valeria-moeda@example.com")
    ledger = LedgerService(db_session)

    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    expense = await ledger.create_account(user.id, "Mercado", AccountType.EXPENSE)

    with pytest.raises(ValidationAppError):
        await ledger.post_entry(
            user.id,
            "Compra em dólar numa conta em reais",
            occurred_on=date(2026, 12, 1),
            lines=[
                PostedLine(expense.id, Decimal("50.00"), "USD"),
                PostedLine(wallet.id, Decimal("-50.00"), "USD"),
            ],
        )


@pytest.mark.asyncio
async def test_opening_balance_account_is_separate_per_currency(db_session: AsyncSession):
    """D5: a conta de patrimônio inicial em BRL não pode ser reaproveitada
    para o saldo inicial de uma conta em outra moeda — misturaria moedas
    na mesma conta de patrimônio."""
    user = await _make_user(db_session, "wagner-moedas@example.com")
    ledger = LedgerService(db_session)

    await ledger.create_account(user.id, "Carteira", AccountType.ASSET, initial_balance=Decimal("100.00"))
    await ledger.create_account(
        user.id, "Conta em dólar", AccountType.ASSET, currency="USD", initial_balance=Decimal("50.00")
    )

    accounts = await ledger.list_accounts(user.id)
    equity_accounts = {a.currency: a for a in accounts if a.type == AccountType.EQUITY}
    assert set(equity_accounts) == {"BRL", "USD"}
    assert await ledger.get_balance(user.id, equity_accounts["BRL"].id) == Decimal("100.00")
    assert await ledger.get_balance(user.id, equity_accounts["USD"].id) == Decimal("50.00")
