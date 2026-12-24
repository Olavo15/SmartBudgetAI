from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.categorization.domain import MIN_SAMPLES_FOR_SUGGESTION
from app.modules.categorization.service import CategorizationService
from app.modules.evaluation.repository import ForecastSnapshotRepository
from app.modules.evaluation.service import EvaluationService
from app.modules.feedback.domain import FeedbackRating
from app.modules.feedback.service import FeedbackService
from app.modules.identity.service import IdentityService
from app.modules.planning.domain import first_day_of_month
from app.modules.transactions.models import CategoryKind
from app.modules.transactions.service import TransactionService


async def _setup(db_session: AsyncSession, email: str):
    identity = IdentityService(db_session)
    user = await identity.register(email, "s3nha-forte", "Teste")
    ledger = LedgerService(db_session)
    wallet = await ledger.create_account(user.id, "Carteira", AccountType.ASSET)
    income_account = await ledger.create_account(user.id, "Salário", AccountType.INCOME)
    expense_account = await ledger.create_account(user.id, "Despesas", AccountType.EXPENSE)
    return user, wallet, income_account, expense_account


@pytest.mark.asyncio
async def test_snapshot_forecast_is_idempotent(db_session: AsyncSession):
    user, wallet, income_account, expense_account = await _setup(db_session, "eval-a@example.com")
    transactions = TransactionService(db_session)
    # U5: precisa de pelo menos 3 meses FECHADOS reais para o histórico
    # deixar de ser "insuficiente" (ver PredictionService.forecast_next_month).
    for i in (1, 2, 3):
        await transactions.record_income(
            user.id, "Salário", add_months(date.today(), -i), Decimal("1000.00"), wallet.id, income_account.id
        )

    evaluation = EvaluationService(db_session)
    await evaluation.snapshot_forecast_if_needed(user.id)

    # Uma nova transação muda o que forecast_next_month calcularia agora,
    # mas o snapshot já gravado para este mês deve permanecer o mesmo
    # (é um baseline imutável, não um valor que se atualiza sozinho).
    await transactions.record_income(
        user.id, "Bônus", add_months(date.today(), -1), Decimal("5000.00"), wallet.id, income_account.id
    )
    await evaluation.snapshot_forecast_if_needed(user.id)

    snapshots = await evaluation.list_forecast_snapshots(user.id)
    assert len(snapshots) == 1
    # Média móvel dos 3 meses reais, R$ 1000,00 em cada: 3000/3 = 1000.00 —
    # não muda com o bônus lançado depois do primeiro snapshot.
    assert snapshots[0].predicted_income == Decimal("1000.00")


@pytest.mark.asyncio
async def test_forecast_accuracy_skips_months_not_yet_closed(db_session: AsyncSession):
    user, wallet, income_account, expense_account = await _setup(db_session, "eval-b@example.com")
    evaluation = EvaluationService(db_session)
    await evaluation.snapshot_forecast_if_needed(user.id)

    accuracy = await evaluation.forecast_accuracy(user.id)

    assert accuracy == []


@pytest.mark.asyncio
async def test_forecast_accuracy_compares_prediction_to_real_outcome(db_session: AsyncSession):
    user, wallet, income_account, expense_account = await _setup(db_session, "eval-c@example.com")
    transactions = TransactionService(db_session)
    evaluation = EvaluationService(db_session)

    today = date.today()
    current_month_start = first_day_of_month(today)
    past_horizon = add_months(current_month_start, -1)

    # Simula um snapshot feito no passado para o mês anterior (já fechado).
    await ForecastSnapshotRepository(db_session).get_or_create(
        user_id=user.id,
        horizon_month=past_horizon,
        basis_months=6,
        predicted_income=Decimal("1000.00"),
        predicted_expense=Decimal("500.00"),
        predicted_net_worth=Decimal("2000.00"),
    )
    await db_session.flush()

    await transactions.record_income(
        user.id, "Salário", past_horizon, Decimal("1100.00"), wallet.id, income_account.id
    )

    results = await evaluation.forecast_accuracy(user.id)

    assert len(results) == 1
    result = results[0]
    assert result.horizon_month == past_horizon
    assert result.predicted_income == Decimal("1000.00")
    assert result.actual_income == Decimal("1100.00")
    assert result.income_error_pct == Decimal("9.09")


@pytest.mark.asyncio
async def test_categorization_accuracy_tracks_matches_and_mismatches(db_session: AsyncSession):
    user, wallet, income_account, expense_account = await _setup(db_session, "eval-d@example.com")
    transactions = TransactionService(db_session)
    categorization = CategorizationService(db_session)
    evaluation = EvaluationService(db_session)

    mercado = await transactions.create_category(user.id, "Mercado", CategoryKind.EXPENSE)
    lazer = await transactions.create_category(user.id, "Lazer", CategoryKind.EXPENSE)

    # Sem sugestão possível ainda (poucas amostras) -> não deve contar como avaliado.
    await evaluation.record_categorization_outcome(user.id, "Mercado Extra", mercado.id)
    await categorization.learn(user.id, "Mercado Extra", mercado.id)

    for _ in range(MIN_SAMPLES_FOR_SUGGESTION):
        await categorization.learn(user.id, "Mercado Extra compras do mes", mercado.id)

    # Agora já há sugestão: escolha bate com o que o modelo sugeriria.
    await evaluation.record_categorization_outcome(user.id, "Mercado Extra compras do mes", mercado.id)

    # E um caso onde a escolha do usuário diverge da sugestão do modelo.
    await evaluation.record_categorization_outcome(user.id, "Mercado Extra compras do mes", lazer.id)

    accuracy = await evaluation.categorization_accuracy(user.id)

    assert accuracy.evaluated_count == 2
    assert accuracy.matched_count == 1
    assert accuracy.accuracy_pct == Decimal("50.00")


@pytest.mark.asyncio
async def test_feedback_quality_aggregates_by_subject_type(db_session: AsyncSession):
    user, *_rest = await _setup(db_session, "eval-e@example.com")
    feedback = FeedbackService(db_session)
    evaluation = EvaluationService(db_session)

    await feedback.submit(user.id, "highlight", "highlight:a", FeedbackRating.HELPFUL)
    await feedback.submit(user.id, "highlight", "highlight:b", FeedbackRating.HELPFUL)
    await feedback.submit(user.id, "highlight", "highlight:c", FeedbackRating.NOT_HELPFUL)
    await feedback.submit(user.id, "forecast", "forecast:x", FeedbackRating.NOT_HELPFUL)

    results = await evaluation.feedback_quality(user.id)
    by_subject = {r.subject_type: r for r in results}

    assert by_subject["highlight"].helpful_count == 2
    assert by_subject["highlight"].not_helpful_count == 1
    assert by_subject["highlight"].helpful_ratio_pct == Decimal("66.67")
    assert by_subject["forecast"].helpful_ratio_pct == Decimal("0.00")
