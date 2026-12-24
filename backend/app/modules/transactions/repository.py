import uuid
from datetime import date

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.models import Account, JournalEntry, JournalLine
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
        transação por transação (ver TransactionService.list_transactions_detailed).

        D4: SEM paginação de propósito — usado só por análises internas que
        precisam do histórico inteiro de uma vez (ver BehaviorService, que
        procura padrões recorrentes). A tela "Transações" usa a versão
        paginada abaixo (list_transaction_page_keys_for_user +
        list_with_ledger_data_for_ids)."""
        result = await self._session.execute(
            select(Transaction, JournalEntry, JournalLine, Account)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(Transaction.user_id == user_id)
            .order_by(Transaction.created_at.desc())
        )
        return list(result.all())

    async def list_transaction_page_keys_for_user(
        self, user_id: uuid.UUID, before: tuple[date, uuid.UUID] | None, limit: int
    ) -> list[tuple[date, uuid.UUID]]:
        """D4: página de ids ordenada pela DATA DO GASTO (`occurred_on`), não
        pela data de CRIAÇÃO do registro — um gasto lançado hoje com data de
        ontem (U3) aparecia fora de ordem. Paginação por keyset: `before` é
        o par `(occurred_on, id)` do último item da página anterior, não um
        offset — não refaz a varredura das páginas já vistas e não
        pula/repete linhas se uma transação for criada/apagada entre duas
        chamadas.

        Devolve só os ids (+ a data, para o chamador montar o cursor da
        próxima página) porque o JOIN completo (ver
        list_with_ledger_data_for_ids) produz várias linhas por transação —
        paginar DEPOIS do JOIN cortaria uma transação no meio das linhas."""
        stmt = (
            select(Transaction.id, JournalEntry.occurred_on)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .where(Transaction.user_id == user_id)
        )
        if before is not None:
            stmt = stmt.where(tuple_(JournalEntry.occurred_on, Transaction.id) < tuple_(*before))
        stmt = stmt.order_by(JournalEntry.occurred_on.desc(), Transaction.id.desc()).limit(limit)
        result = await self._session.execute(stmt)
        return [(row.occurred_on, row.id) for row in result.all()]

    async def list_with_ledger_data_for_ids(
        self, user_id: uuid.UUID, transaction_ids: list[uuid.UUID]
    ) -> list[tuple[Transaction, JournalEntry, JournalLine, Account]]:
        """Mesmo JOIN de list_with_ledger_data, restrito aos ids de UMA
        página (ver list_transaction_page_keys_for_user) — a ordem de
        exibição final é responsabilidade de quem chama (usa a ordem dos
        ids da página, não a ordem de retorno desta query)."""
        if not transaction_ids:
            return []
        result = await self._session.execute(
            select(Transaction, JournalEntry, JournalLine, Account)
            .join(JournalEntry, Transaction.journal_entry_id == JournalEntry.id)
            .join(JournalLine, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(Transaction.user_id == user_id, Transaction.id.in_(transaction_ids))
        )
        return list(result.all())

    # BL-06: sum_amount/sum_amounts_by_category/sum_amounts_by_month_and_category
    # (agregados a partir desta tabela) foram removidos — compra de
    # cartão, obrigação e regra recorrente nunca criam uma `Transaction`,
    # só uma `JournalEntry`, e qualquer agregado "por categoria" que parta
    # só daqui ignorava esse gasto por completo. Ver
    # JournalRepository.sum_signed_amount_by_category, usado por
    # TransactionService.monthly_amount(s)_by_category(_and_month).
