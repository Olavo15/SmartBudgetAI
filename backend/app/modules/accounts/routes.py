import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db_session
from app.modules.accounts.schemas import (
    AccountBalanceResponse,
    AccountCreateRequest,
    AccountResponse,
    AccountUpdateRequest,
    JournalEntryCreateRequest,
    JournalEntryResponse,
)
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.identity.dependencies import get_current_user
from app.modules.identity.models import User

router = APIRouter(tags=["accounts"])


def get_ledger_service(session: AsyncSession = Depends(get_db_session)) -> LedgerService:
    return LedgerService(session)


@router.get("/accounts", response_model=list[AccountResponse])
async def list_accounts(
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
) -> list[AccountResponse]:
    # A16: inclui o saldo aqui (uma única query agregada) para a tela não
    # precisar de uma chamada HTTP por conta.
    pairs = await ledger.list_accounts_with_balance(current_user.id)
    return [_account_response(account, balance) for account, balance in pairs]


def _account_response(account, balance: Decimal) -> AccountResponse:
    return AccountResponse(
        id=account.id,
        name=account.name,
        type=account.type,
        currency=account.currency,
        is_active=account.is_active,
        balance=balance,
    )


@router.post("/accounts", response_model=AccountResponse, status_code=201)
async def create_account(
    payload: AccountCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
) -> AccountResponse:
    account = await ledger.create_account(
        current_user.id, payload.name, payload.type, payload.currency, payload.initial_balance
    )
    balance = await ledger.get_balance_as_of(current_user.id, account.id, date.today())
    await db.commit()
    return _account_response(account, balance)


@router.patch("/accounts/{account_id}", response_model=AccountResponse)
async def update_account(
    account_id: uuid.UUID,
    payload: AccountUpdateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
) -> AccountResponse:
    account = await ledger.update_account(current_user.id, account_id, payload.name, payload.is_active)
    balance = await ledger.get_balance_as_of(current_user.id, account_id, date.today())
    await db.commit()
    return _account_response(account, balance)


@router.delete("/accounts/{account_id}", status_code=204)
async def delete_account(
    account_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
) -> None:
    await ledger.delete_account(current_user.id, account_id)
    await db.commit()


@router.get("/accounts/{account_id}/balance", response_model=AccountBalanceResponse)
async def get_account_balance(
    account_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
):
    account = await ledger.get_account(current_user.id, account_id)
    balance = await ledger.get_balance(current_user.id, account_id)
    return AccountBalanceResponse(account_id=account_id, balance=balance, currency=account.currency)


@router.post("/ledger/entries", response_model=JournalEntryResponse, status_code=201)
async def create_journal_entry(
    payload: JournalEntryCreateRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
):
    lines = [PostedLine(line.account_id, line.amount, line.currency) for line in payload.lines]
    entry = await ledger.post_entry(current_user.id, payload.description, payload.occurred_on, lines)
    await db.commit()
    return entry


@router.post("/ledger/entries/{entry_id}/reverse", response_model=JournalEntryResponse, status_code=201)
async def reverse_journal_entry(
    entry_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
    ledger: LedgerService = Depends(get_ledger_service),
):
    entry = await ledger.reverse_entry(current_user.id, entry_id)
    await db.commit()
    return entry
