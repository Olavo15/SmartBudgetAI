import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.domain import AccountType
from app.modules.accounts.models import Account, JournalEntry, JournalLine
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.models import Category, Transaction


class CategoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, category: Category) -> None:
        self._session.add(category)

    async def get_by_id(self, category_id: uuid.UUID) -> Category | None:
        result = await self._session.execute(select(Category).where(Category.id == category_id))
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Category]:
        result = await self._session.execute(
            select(Category).where(Category.user_id == user_id).order_by(Category.name)
        )
        return list(result.scalars().all())

    async def list_by_ids(self, category_ids: list[uuid.UUID]) -> list[Category]:
        if not category_ids:
            return []
        result = await self._session.execute(select(Category).where(Category.id.in_(category_ids)))
        return list(result.scalars().all())


class TransactionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, transaction: Transaction) -> None:
        self._session.add(transaction)

    async def delete(self, transaction: Transaction) -> None:
        await self._session.delete(transaction)

    async def get_by_id(self, transaction_id: uuid.UUID) -> Transaction | None:
        result = await self._session.execute(select(Transaction).where(Transaction.id == transaction_id))
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Transaction]:
        result = await self._session.execute(
            select(Transaction)
            .where(Transaction.user_id == user_id)
            .order_by(Transaction.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_with_ledger_data(
        self, user_id: uuid.UUID
    ) -> list[tuple[Transaction, JournalEntry, JournalLine, Account]]:
        """Todas as transações do usuário já com o lançamento, as linhas e as
        contas correspondentes, numa única query — evita buscar entry+contas
        transação por transação (ver TransactionService.list_transactions_detailed)."""
        result = await self._session.execute(
            select(Transaction, JournalEntry, JournalLine, Account)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(Transaction.user_id == user_id)
            .order_by(Transaction.created_at.desc())
        )
        return list(result.all())

    async def sum_amount(
        self,
        user_id: uuid.UUID,
        kind: TransactionKind,
        start: date,
        end: date,
        category_id: uuid.UUID | None = None,
    ) -> Decimal:
        """Soma o valor das transações de um tipo (receita/despesa) no período
        [start, end). O valor de cada transação é o módulo da linha do lado
        receita/despesa do lançamento (a outra linha é o lado caixa)."""
        side_type = AccountType.EXPENSE if kind == TransactionKind.EXPENSE else AccountType.INCOME
        conditions = [
            Transaction.user_id == user_id,
            Transaction.kind == kind,
            Account.type == side_type,
            JournalEntry.occurred_on >= start,
            JournalEntry.occurred_on < end,
        ]
        if category_id is not None:
            conditions.append(Transaction.category_id == category_id)

        result = await self._session.execute(
            select(func.coalesce(func.sum(func.abs(JournalLine.amount)), 0))
            .select_from(Transaction)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(*conditions)
        )
        return Decimal(result.scalar_one())

    async def sum_amounts_by_category(
        self, user_id: uuid.UUID, kind: TransactionKind, start: date, end: date
    ) -> dict[uuid.UUID, Decimal]:
        """A16: mesma soma de `sum_amount`, mas agregada por categoria numa
        única consulta (`GROUP BY`) — evita uma query por categoria (ver
        orçamento mensal e o detalhamento por categoria dos relatórios, que
        antes chamavam `sum_amount` uma vez para CADA categoria do
        usuário)."""
        side_type = AccountType.EXPENSE if kind == TransactionKind.EXPENSE else AccountType.INCOME
        result = await self._session.execute(
            select(Transaction.category_id, func.coalesce(func.sum(func.abs(JournalLine.amount)), 0))
            .select_from(Transaction)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(
                Transaction.user_id == user_id,
                Transaction.kind == kind,
                Account.type == side_type,
                JournalEntry.occurred_on >= start,
                JournalEntry.occurred_on < end,
                Transaction.category_id.isnot(None),
            )
            .group_by(Transaction.category_id)
        )
        return {category_id: Decimal(total) for category_id, total in result.all()}

    async def sum_amounts_by_month_and_category(
        self, user_id: uuid.UUID, kind: TransactionKind, start: date, end: date
    ) -> dict[tuple[date, uuid.UUID], Decimal]:
        """A16: agregação por (mês, categoria) numa única consulta — evita
        uma consulta por categoria POR mês (ver BehaviorService.
        category_habits, que comparava até 6 meses de cada categoria do
        usuário, uma consulta de cada vez). A chave do dicionário é o
        primeiro dia do mês (UTC, igual a `JournalEntry.occurred_on`)."""
        side_type = AccountType.EXPENSE if kind == TransactionKind.EXPENSE else AccountType.INCOME
        month_start = func.date_trunc("month", JournalEntry.occurred_on).label("month_start")
        result = await self._session.execute(
            select(month_start, Transaction.category_id, func.coalesce(func.sum(func.abs(JournalLine.amount)), 0))
            .select_from(Transaction)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(
                Transaction.user_id == user_id,
                Transaction.kind == kind,
                Account.type == side_type,
                JournalEntry.occurred_on >= start,
                JournalEntry.occurred_on < end,
                Transaction.category_id.isnot(None),
            )
            .group_by(month_start, Transaction.category_id)
        )
        return {
            (bucket.date(), category_id): Decimal(total) for bucket, category_id, total in result.all()
        }
