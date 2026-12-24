import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.pagination import InvalidCursorError, decode_date_cursor, encode_date_cursor
from app.database.session import get_db_session
from app.modules.categorization.service import CategorizationService
from app.modules.evaluation.service import EvaluationService
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User
from app.modules.transactions.schemas import (
    CategoryCreateRequest,
    CategoryResponse,
    ExpenseCreateRequest,
    IncomeCreateRequest,
    RecategorizeRequest,
    TransactionResponse,
    TransactionUpdateRequest,
    TransferCreateRequest,
)
from app.modules.transactions.service import TransactionDetail, TransactionService

router = APIRouter(tags=["transactions"])


def get_transaction_service(session: AsyncSession = Depends(get_db_session)) -> TransactionService:
    return TransactionService(session)


def get_categorization_service(session: AsyncSession = Depends(get_db_session)) -> CategorizationService:
    return CategorizationService(session)


def get_evaluation_service(session: AsyncSession = Depends(get_db_session)) -> EvaluationService:
    return EvaluationService(session)


def _transaction_response(detail: TransactionDetail) -> TransactionResponse:
    return TransactionResponse(
        id=detail.transaction.id,
        journal_entry_id=detail.transaction.journal_entry_id,
        category_id=detail.transaction.category_id,
        kind=detail.transaction.kind,
        is_reconciled=detail.transaction.is_reconciled,
        description=detail.description,
        occurred_on=detail.occurred_on,
        amount=detail.amount,
        currency=detail.currency,
        category_name=detail.category_name,
        account_label=detail.account_label,
    )


@router.get("/categories", response_model=list[CategoryResponse])
async def list_categories(
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> list:
    return await service.list_categories(current_user.id)


@router.post("/categories", response_model=CategoryResponse, status_code=201)
async def create_category(
    payload: CategoryCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
):
    category = await service.create_category(current_user.id, payload.name, payload.kind)
    await db.commit()
    return category


@router.get("/transactions", response_model=list[TransactionResponse])
async def list_transactions(
    response: Response,
    cursor: str | None = Query(None, description="Cursor da próxima página (ver cabeçalho X-Next-Cursor)."),
    limit: int = Query(200, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> list[TransactionResponse]:
    # D4: página ordenada pela data do gasto, não pela data de criação do
    # registro — antes, a tela baixava o histórico inteiro de uma vez.
    # `cursor`/`limit` são opcionais e o formato da resposta não muda
    # (continua uma lista simples) para não quebrar nenhum cliente hoje;
    # o cursor da PRÓXIMA página vem no cabeçalho `X-Next-Cursor` (ausente
    # quando não há mais páginas).
    try:
        before = decode_date_cursor(cursor) if cursor else None
        details, next_cursor = await service.list_transactions_detailed_page(
            current_user.id, before=before, limit=limit
        )
    except InvalidCursorError as exc:
        raise ValidationAppError(str(exc)) from exc
    if next_cursor is not None:
        response.headers["X-Next-Cursor"] = encode_date_cursor(*next_cursor)
    return [_transaction_response(d) for d in details]


@router.post("/transactions/expenses", response_model=TransactionResponse, status_code=201)
async def create_expense(
    payload: ExpenseCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
    categorization: CategorizationService = Depends(get_categorization_service),
    evaluation: EvaluationService = Depends(get_evaluation_service),
) -> TransactionResponse:
    transaction = await service.record_expense(
        current_user.id,
        payload.description,
        payload.occurred_on,
        payload.amount,
        payload.from_account_id,
        payload.expense_account_id,
        payload.category_id,
        payload.currency,
    )
    if payload.category_id is not None:
        await evaluation.record_categorization_outcome(current_user.id, payload.description, payload.category_id)
        await categorization.learn(current_user.id, payload.description, payload.category_id)
    detail = await service.get_detail(current_user.id, transaction)
    await db.commit()
    return _transaction_response(detail)


@router.post("/transactions/incomes", response_model=TransactionResponse, status_code=201)
async def create_income(
    payload: IncomeCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
    categorization: CategorizationService = Depends(get_categorization_service),
    evaluation: EvaluationService = Depends(get_evaluation_service),
) -> TransactionResponse:
    transaction = await service.record_income(
        current_user.id,
        payload.description,
        payload.occurred_on,
        payload.amount,
        payload.to_account_id,
        payload.income_account_id,
        payload.category_id,
        payload.currency,
    )
    if payload.category_id is not None:
        await evaluation.record_categorization_outcome(current_user.id, payload.description, payload.category_id)
        await categorization.learn(current_user.id, payload.description, payload.category_id)
    detail = await service.get_detail(current_user.id, transaction)
    await db.commit()
    return _transaction_response(detail)


@router.post("/transactions/transfers", response_model=TransactionResponse, status_code=201)
async def create_transfer(
    payload: TransferCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> TransactionResponse:
    transaction = await service.record_transfer(
        current_user.id,
        payload.description,
        payload.occurred_on,
        payload.amount,
        payload.from_account_id,
        payload.to_account_id,
        payload.currency,
    )
    detail = await service.get_detail(current_user.id, transaction)
    await db.commit()
    return _transaction_response(detail)


@router.patch("/transactions/{transaction_id}", response_model=TransactionResponse)
async def update_transaction(
    transaction_id: uuid.UUID,
    payload: TransactionUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> TransactionResponse:
    wants_category_update = payload.clear_category or payload.category_id is not None
    transaction = await service.update_transaction(
        current_user.id,
        transaction_id,
        description=payload.description,
        occurred_on=payload.occurred_on,
        amount=payload.amount,
        category_id=None if payload.clear_category else payload.category_id,
        update_category=wants_category_update,
    )
    detail = await service.get_detail(current_user.id, transaction)
    await db.commit()
    return _transaction_response(detail)


@router.delete("/transactions/{transaction_id}", status_code=204)
async def delete_transaction(
    transaction_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> None:
    await service.delete_transaction(current_user.id, transaction_id)
    await db.commit()


@router.post("/transactions/{transaction_id}/reconcile", response_model=TransactionResponse)
async def reconcile_transaction(
    transaction_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> TransactionResponse:
    transaction = await service.reconcile(current_user.id, transaction_id)
    detail = await service.get_detail(current_user.id, transaction)
    await db.commit()
    return _transaction_response(detail)


@router.post("/transactions/{transaction_id}/unreconcile", response_model=TransactionResponse)
async def unreconcile_transaction(
    transaction_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
) -> TransactionResponse:
    """A19: único jeito de voltar a editar/excluir uma transação conciliada
    — ver TransactionService.update_transaction/delete_transaction."""
    transaction = await service.unreconcile(current_user.id, transaction_id)
    detail = await service.get_detail(current_user.id, transaction)
    await db.commit()
    return _transaction_response(detail)


@router.post("/transactions/{transaction_id}/recategorize", response_model=TransactionResponse)
async def recategorize_transaction(
    transaction_id: uuid.UUID,
    payload: RecategorizeRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    service: TransactionService = Depends(get_transaction_service),
    categorization: CategorizationService = Depends(get_categorization_service),
    evaluation: EvaluationService = Depends(get_evaluation_service),
) -> TransactionResponse:
    transaction = await service.recategorize(current_user.id, transaction_id, payload.category_id)
    detail = await service.get_detail(current_user.id, transaction)
    await evaluation.record_categorization_outcome(current_user.id, detail.description, payload.category_id)
    await categorization.learn(current_user.id, detail.description, payload.category_id)
    await db.commit()
    return _transaction_response(detail)
