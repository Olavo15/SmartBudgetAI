from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.service import IdentityService
from app.modules.predictions.service import PredictionService
from app.modules.transactions.service import TransactionService

TODAY = date.today()


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    income_account = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    transactions = TransactionService(db_session)
    return user, wallet, income_account, expense_account, transactions


@pytest.mark.asyncio
async def test_forecast_without_history_is_flagged_insufficient(db_session: AsyncSession):
    user, *_rest = await _setup(db_session, "predict-a@example.com")
    predictions = PredictionService(db_session)

    forecast = await predictions.forecast_next_month(user.id)

    # U5: sem nenhum lançamento, não há mês nenhum para basear uma média —
    # `income`/`expense` None (em vez de "0,00" fabricado) deixa isso
    # explícito para quem consome a resposta.
    assert forecast.insufficient_history is True
    assert forecast.income is None
    assert forecast.expense is None


@pytest.mark.asyncio
async def test_forecast_averages_historical_months(db_session: AsyncSession):
    user, wallet, income_account, expense_account, transactions = await _setup(db_session, "predict-b@example.com")

    # U5: exige ao menos 3 meses FECHADOS reais — com só 2, o histórico
    # continua insuficiente mesmo havendo lançamentos.
    await transactions.record_income(
        user.id, "Salário", add_months(TODAY, -1), Decimal("1000.00"), wallet.id, income_account.id
    )
    await transactions.record_income(
        user.id, "Salário", add_months(TODAY, -2), Decimal("2000.00"), wallet.id, income_account.id
    )
    await transactions.record_income(
        user.id, "Salário", add_months(TODAY, -3), Decimal("3000.00"), wallet.id, income_account.id
    )

    predictions = PredictionService(db_session)
    forecast = await predictions.forecast_next_month(user.id)

    assert forecast.insufficient_history is False
    assert forecast.income is not None
    assert forecast.income.expected == Decimal("2000.00")
    assert forecast.income.lower <= forecast.income.expected <= forecast.income.upper
    assert forecast.projected_net_worth is not None


@pytest.mark.asyncio
async def test_forecast_ignores_months_before_first_activity(db_session: AsyncSession):
    """U5: um único mês fechado de R$ 6.000 não pode virar "previsão de
    R$ 1.000" (6000 dividido por um histórico de 6 posições fixas, as outras
    5 sendo meses anteriores ao início do uso do app, tratados como renda
    zero). Com só 1 mês real, o histórico continua insuficiente."""
    user, wallet, income_account, expense_account, transactions = await _setup(db_session, "predict-d@example.com")

    await transactions.record_income(
        user.id, "Salário", add_months(TODAY, -1), Decimal("6000.00"), wallet.id, income_account.id
    )

    predictions = PredictionService(db_session)
    forecast = await predictions.forecast_next_month(user.id)

    assert forecast.insufficient_history is True
    assert forecast.income is None


@pytest.mark.asyncio
async def test_forecast_horizon_is_next_calendar_month(db_session: AsyncSession):
    user, *_rest = await _setup(db_session, "predict-c@example.com")
    predictions = PredictionService(db_session)

    forecast = await predictions.forecast_next_month(user.id)

    expected_horizon = add_months(TODAY.replace(day=1), 1)
    assert forecast.horizon_month == expected_horizon
