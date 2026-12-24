import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.models import Account, JournalEntry, JournalLine
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.transactions.domain import InvalidTransferError, TransactionKind, validate_transfer
from app.modules.transactions.models import Category, CategoryKind, Transaction
from app.modules.transactions.repository import CategoryRepository, TransactionRepository

# D4: tamanho de página default da tela "Transações" — generoso o bastante
# para não mudar o que a imensa maioria dos usuários vê hoje (poucas
# centenas de transações acumuladas), mas finito: sem isto, a consulta
# crescia para sempre junto com o histórico do usuário.
_DEFAULT_TRANSACTIONS_PAGE_SIZE = 200


@dataclass(frozen=True)
class TransactionDetail:
    transaction: Transaction
    description: str
    occurred_on: date
    amount: Decimal
    currency: str
    category_name: str | None
    account_label: str


class TransactionService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._categories = CategoryRepository(session)
        self._transactions = TransactionRepository(session)
        self._ledger = LedgerService(session)

    async def create_category(self, user_id: uuid.UUID, name: str, kind: CategoryKind) -> Category:
        category = Category(user_id=user_id, name=name, kind=kind)
        self._categories.add(category)
        await self._db.flush()
        return category

    async def list_categories(self, user_id: uuid.UUID) -> list[Category]:
        return await self._categories.list_for_user(user_id)

    async def list_categories_by_ids(self, category_ids: list[uuid.UUID]) -> list[Category]:
        return await self._categories.list_by_ids(category_ids)

    async def _get_owned_category(self, user_id: uuid.UUID, category_id: uuid.UUID) -> Category:
        category = await self._categories.get_by_id(category_id)
        if category is None:
            raise NotFoundError("Categoria não encontrada.")
        if category.user_id != user_id:
            raise ForbiddenError("Categoria não pertence ao usuário.")
        return category

    async def record_expense(
        self,
        user_id: uuid.UUID,
        description: str,
        occurred_on: date,
        amount: Decimal,
        from_account_id: uuid.UUID,
        expense_account_id: uuid.UUID,
        category_id: uuid.UUID | None = None,
        currency: str = "BRL",
    ) -> Transaction:
        if category_id is not None:
            await self._get_owned_category(user_id, category_id)
        # U13: contas arquivadas não aceitam lançamento novo (checagem só
        # do lado do servidor antes era inexistente).
        await self._ledger.assert_account_active(user_id, from_account_id)
        await self._ledger.assert_account_active(user_id, expense_account_id)

        entry = await self._ledger.post_entry(
            user_id,
            description,
            occurred_on,
            lines=[
                PostedLine(expense_account_id, amount, currency),
                PostedLine(from_account_id, -amount, currency),
            ],
            category_id=category_id,
        )
        transaction = Transaction(
            user_id=user_id,
            journal_entry_id=entry.id,
            category_id=category_id,
            kind=TransactionKind.EXPENSE,
        )
        self._transactions.add(transaction)
        await self._db.flush()
        return transaction

    async def record_income(
        self,
        user_id: uuid.UUID,
        description: str,
        occurred_on: date,
        amount: Decimal,
        to_account_id: uuid.UUID,
        income_account_id: uuid.UUID,
        category_id: uuid.UUID | None = None,
        currency: str = "BRL",
    ) -> Transaction:
        if category_id is not None:
            await self._get_owned_category(user_id, category_id)
        await self._ledger.assert_account_active(user_id, to_account_id)
        await self._ledger.assert_account_active(user_id, income_account_id)

        entry = await self._ledger.post_entry(
            user_id,
            description,
            occurred_on,
            lines=[
                PostedLine(to_account_id, amount, currency),
                PostedLine(income_account_id, -amount, currency),
            ],
            category_id=category_id,
        )
        transaction = Transaction(
            user_id=user_id,
            journal_entry_id=entry.id,
            category_id=category_id,
            kind=TransactionKind.INCOME,
        )
        self._transactions.add(transaction)
        await self._db.flush()
        return transaction

    async def record_transfer(
        self,
        user_id: uuid.UUID,
        description: str,
        occurred_on: date,
        amount: Decimal,
        from_account_id: uuid.UUID,
        to_account_id: uuid.UUID,
        currency: str = "BRL",
    ) -> Transaction:
        try:
            validate_transfer(from_account_id, to_account_id)
        except InvalidTransferError as exc:
            raise ValidationAppError(str(exc)) from exc
        await self._ledger.assert_account_active(user_id, from_account_id)
        await self._ledger.assert_account_active(user_id, to_account_id)

        entry = await self._ledger.post_entry(
            user_id,
            description,
            occurred_on,
            lines=[
                PostedLine(to_account_id, amount, currency),
                PostedLine(from_account_id, -amount, currency),
            ],
        )
        transaction = Transaction(
            user_id=user_id,
            journal_entry_id=entry.id,
            category_id=None,
            kind=TransactionKind.TRANSFER,
        )
        self._transactions.add(transaction)
        await self._db.flush()
        return transaction

    async def list_transactions(self, user_id: uuid.UUID) -> list[Transaction]:
        return await self._transactions.list_for_user(user_id)

    async def get_detail(self, user_id: uuid.UUID, transaction: Transaction) -> TransactionDetail:
        entry = await self._ledger.get_entry(user_id, transaction.journal_entry_id)

        positive_account = None
        negative_account = None
        non_cash_amount: Decimal | None = None
        currency = "BRL"
        for line in entry.lines:
            account = await self._ledger.get_account(user_id, line.account_id)
            currency = line.currency
            if line.amount > 0:
                positive_account = account
            else:
                negative_account = account
            if account.type not in (AccountType.ASSET, AccountType.LIABILITY):
                non_cash_amount = abs(line.amount)

        if transaction.kind == TransactionKind.TRANSFER:
            amount = abs(entry.lines[0].amount) if entry.lines else Decimal("0")
            account_label = (
                f"{negative_account.name} → {positive_account.name}"
                if negative_account and positive_account
                else ""
            )
        elif transaction.kind == TransactionKind.INCOME:
            amount = non_cash_amount or Decimal("0")
            account_label = positive_account.name if positive_account else ""
        else:
            amount = non_cash_amount or Decimal("0")
            account_label = negative_account.name if negative_account else ""

        category = (
            await self._get_owned_category(user_id, transaction.category_id)
            if transaction.category_id
            else None
        )

        return TransactionDetail(
            transaction=transaction,
            description=entry.description,
            occurred_on=entry.occurred_on,
            amount=amount,
            currency=currency,
            category_name=category.name if category else None,
            account_label=account_label,
        )

    async def list_transactions_detailed(self, user_id: uuid.UUID) -> list[TransactionDetail]:
        """Histórico INTEIRO, sem paginação — só para uso interno (ver
        BehaviorService), que precisa de todas as transações para detectar
        padrões recorrentes. A tela "Transações" usa
        list_transactions_detailed_page."""
        rows = await self._transactions.list_with_ledger_data(user_id)
        order: list[uuid.UUID] = []
        seen: set[uuid.UUID] = set()
        for transaction, *_ in rows:
            if transaction.id not in seen:
                seen.add(transaction.id)
                order.append(transaction.id)
        return await self._build_details(rows, order)

    async def list_transactions_detailed_page(
        self,
        user_id: uuid.UUID,
        before: tuple[date, uuid.UUID] | None = None,
        limit: int = _DEFAULT_TRANSACTIONS_PAGE_SIZE,
    ) -> tuple[list[TransactionDetail], tuple[date, uuid.UUID] | None]:
        """D4: mesmo resultado de list_transactions_detailed, mas por
        página — ordenada pela DATA DO GASTO (`occurred_on`), não pela data
        de criação do registro. `before` é o cursor `(occurred_on, id)`
        devolvido pela chamada anterior (None na primeira página). Devolve
        a página e o cursor da PRÓXIMA (None quando não há mais)."""
        keys = await self._transactions.list_transaction_page_keys_for_user(user_id, before, limit)
        order = [row_id for _, row_id in keys]
        rows = await self._transactions.list_with_ledger_data_for_ids(user_id, order)
        details = await self._build_details(rows, order)
        next_cursor = keys[-1] if len(keys) == limit else None
        return details, next_cursor

    async def _build_details(
        self,
        rows: list[tuple[Transaction, JournalEntry, JournalLine, Account]],
        order: list[uuid.UUID],
    ) -> list[TransactionDetail]:
        by_transaction: dict[uuid.UUID, dict] = {}
        for transaction, entry, line, account in rows:
            bucket = by_transaction.setdefault(
                transaction.id, {"transaction": transaction, "entry": entry, "lines": []}
            )
            bucket["lines"].append((line, account))

        category_ids = [
            by_transaction[tid]["transaction"].category_id
            for tid in order
            if by_transaction[tid]["transaction"].category_id is not None
        ]
        categories_by_id = {c.id: c for c in await self._categories.list_by_ids(category_ids)}

        details: list[TransactionDetail] = []
        for transaction_id in order:
            bucket = by_transaction[transaction_id]
            transaction: Transaction = bucket["transaction"]
            entry = bucket["entry"]

            positive_account = None
            negative_account = None
            non_cash_amount: Decimal | None = None
            currency = "BRL"
            for line, account in bucket["lines"]:
                currency = line.currency
                if line.amount > 0:
                    positive_account = account
                else:
                    negative_account = account
                if account.type not in (AccountType.ASSET, AccountType.LIABILITY):
                    non_cash_amount = abs(line.amount)

            if transaction.kind == TransactionKind.TRANSFER:
                amount = abs(bucket["lines"][0][0].amount) if bucket["lines"] else Decimal("0")
                account_label = (
                    f"{negative_account.name} → {positive_account.name}"
                    if negative_account and positive_account
                    else ""
                )
            elif transaction.kind == TransactionKind.INCOME:
                amount = non_cash_amount or Decimal("0")
                account_label = positive_account.name if positive_account else ""
            else:
                amount = non_cash_amount or Decimal("0")
                account_label = negative_account.name if negative_account else ""

            category = categories_by_id.get(transaction.category_id) if transaction.category_id else None

            details.append(
                TransactionDetail(
                    transaction=transaction,
                    description=entry.description,
                    occurred_on=entry.occurred_on,
                    amount=amount,
                    currency=currency,
                    category_name=category.name if category else None,
                    account_label=account_label,
                )
            )
        return details

    async def reconcile(self, user_id: uuid.UUID, transaction_id: uuid.UUID) -> Transaction:
        transaction = await self._transactions.get_by_id(transaction_id)
        if transaction is None:
            raise NotFoundError("Transação não encontrada.")
        if transaction.user_id != user_id:
            raise ForbiddenError("Transação não pertence ao usuário.")
        transaction.is_reconciled = True
        await self._db.flush()
        return transaction

    async def unreconcile(self, user_id: uuid.UUID, transaction_id: uuid.UUID) -> Transaction:
        """A19: única forma de voltar a editar/excluir uma transação
        conciliada — ver update_transaction/delete_transaction. Separado de
        `reconcile` de propósito: desfazer a conciliação é uma ação
        explícita que o usuário precisa escolher conscientemente, não um
        efeito colateral automático de editar."""
        transaction = await self._transactions.get_by_id(transaction_id)
        if transaction is None:
            raise NotFoundError("Transação não encontrada.")
        if transaction.user_id != user_id:
            raise ForbiddenError("Transação não pertence ao usuário.")
        transaction.is_reconciled = False
        await self._db.flush()
        return transaction

    async def update_transaction(
        self,
        user_id: uuid.UUID,
        transaction_id: uuid.UUID,
        description: str | None = None,
        occurred_on: date | None = None,
        amount: Decimal | None = None,
        category_id: uuid.UUID | None = None,
        update_category: bool = False,
    ) -> Transaction:
        """Corrige dados de uma transação já lançada (ex.: erro de digitação).
        Preserva o balanceamento do lançamento: como toda transação criada por
        este serviço tem exatamente duas linhas (uma positiva, uma negativa),
        alterar o valor só precisa reaplicar o módulo com o sinal já existente
        em cada linha — as contas envolvidas não mudam."""
        transaction = await self._transactions.get_by_id(transaction_id)
        if transaction is None:
            raise NotFoundError("Transação não encontrada.")
        if transaction.user_id != user_id:
            raise ForbiddenError("Transação não pertence ao usuário.")
        # A19: editar uma transação CONCILIADA (já conferida contra o
        # extrato do banco) sem avisar é o próprio bug — o valor/data
        # mudam, mas a tela continua afirmando que bate com o extrato.
        # Exige desfazer a conciliação primeiro (ver unreconcile), uma
        # ação explícita, antes de aceitar qualquer edição.
        if transaction.is_reconciled:
            raise ValidationAppError(
                "Esta transação está conciliada. Desfaça a conciliação antes de editá-la."
            )

        entry = await self._ledger.get_entry(user_id, transaction.journal_entry_id)

        if description is not None:
            entry.description = description
        if occurred_on is not None:
            entry.occurred_on = occurred_on
        if amount is not None:
            if amount <= 0:
                raise ValidationAppError("O valor deve ser maior que zero.")
            for line in entry.lines:
                line.amount = amount if line.amount > 0 else -amount
        if update_category:
            if category_id is not None:
                await self._get_owned_category(user_id, category_id)
            transaction.category_id = category_id
            # BL-06: mantém journal_entries.category_id (fonte do "gasto
            # por categoria") em sincronia — sem isto, recategorizar uma
            # transação continuava contando no orçamento da categoria
            # antiga.
            entry.category_id = category_id

        await self._db.flush()
        return transaction

    async def delete_transaction(self, user_id: uuid.UUID, transaction_id: uuid.UUID) -> None:
        transaction = await self._transactions.get_by_id(transaction_id)
        if transaction is None:
            raise NotFoundError("Transação não encontrada.")
        if transaction.user_id != user_id:
            raise ForbiddenError("Transação não pertence ao usuário.")
        # A19: mesmo raciocínio de update_transaction — excluir sem avisar
        # uma transação já conferida contra o extrato é a própria falha.
        if transaction.is_reconciled:
            raise ValidationAppError(
                "Esta transação está conciliada. Desfaça a conciliação antes de excluí-la."
            )

        entry = await self._ledger.get_entry(user_id, transaction.journal_entry_id)
        # A19: um lançamento já ESTORNADO não pode ser apagado — o estorno
        # continua apontando para ele via `reverses_entry_id` (sem cascade
        # nessa FK, ver JournalEntry), e apagar o original quebraria essa
        # referência com um erro de banco cru em vez de uma mensagem clara.
        if await self._ledger.has_been_reversed(transaction.journal_entry_id):
            raise ValidationAppError(
                "Esta transação já foi estornada e não pode mais ser excluída."
            )
        # A FK de transactions.journal_entry_id -> journal_entries.id não tem
        # cascade; a transação precisa ser apagada antes do lançamento.
        await self._transactions.delete(transaction)
        await self._db.flush()
        await self._ledger.delete_entry(entry)

    async def recategorize(self, user_id: uuid.UUID, transaction_id: uuid.UUID, category_id: uuid.UUID) -> Transaction:
        transaction = await self._transactions.get_by_id(transaction_id)
        if transaction is None:
            raise NotFoundError("Transação não encontrada.")
        if transaction.user_id != user_id:
            raise ForbiddenError("Transação não pertence ao usuário.")
        await self._get_owned_category(user_id, category_id)
        transaction.category_id = category_id
        # BL-06: mesma sincronia de update_transaction — ver lá.
        entry = await self._ledger.get_entry(user_id, transaction.journal_entry_id)
        entry.category_id = category_id
        await self._db.flush()
        return transaction

    async def get_category(self, user_id: uuid.UUID, category_id: uuid.UUID) -> Category:
        return await self._get_owned_category(user_id, category_id)

    async def monthly_amount(
        self,
        user_id: uuid.UUID,
        kind: TransactionKind,
        start: date,
        end: date,
        category_id: uuid.UUID | None = None,
    ) -> Decimal:
        side_type = AccountType.EXPENSE if kind == TransactionKind.EXPENSE else AccountType.INCOME
        if category_id is not None:
            # BL-06: soma direto do razão, agregada por categoria — ao
            # contrário da tabela `transactions` (que nunca vê compra de
            # cartão, obrigação ou regra recorrente), journal_entries.
            # category_id cobre qualquer lançamento categorizado.
            by_category = await self._ledger.sum_income_or_expense_by_category(user_id, side_type, start, end)
            return by_category.get(category_id, Decimal("0"))

        # Sem filtro de categoria: soma direto do razão, não da tabela
        # `transactions` — inclui compras de cartão, obrigações e juros de
        # dívida, que postam `JournalLine` mas nunca criam uma `Transaction`
        # (ver JournalRepository.sum_signed_amount_by_account_type). Sem
        # isto, "despesas do mês" no painel, o alerta de fechamento de mês, a
        # previsão e a avaliação de acurácia ficavam subestimados ou
        # zerados sempre que o gasto real viesse do cartão ou de uma
        # obrigação, não de um lançamento manual.
        return await self._ledger.sum_income_or_expense(user_id, side_type, start, end)

    async def monthly_amounts_by_category(
        self, user_id: uuid.UUID, kind: TransactionKind, start: date, end: date
    ) -> dict[uuid.UUID | None, Decimal]:
        """BL-06: agregado por categoria direto do razão — inclui compra de
        cartão, obrigação e regra recorrente (que nunca criam uma
        `Transaction`, só uma `JournalEntry`). A chave `None` é o total SEM
        categoria (ver reports.CategorySpend "Sem categoria")."""
        side_type = AccountType.EXPENSE if kind == TransactionKind.EXPENSE else AccountType.INCOME
        return await self._ledger.sum_income_or_expense_by_category(user_id, side_type, start, end)

    async def monthly_amounts_by_month_and_category(
        self, user_id: uuid.UUID, kind: TransactionKind, start: date, end: date
    ) -> dict[tuple[date, uuid.UUID | None], Decimal]:
        """BL-06: mesma agregação de `monthly_amounts_by_category`, mas por
        (mês, categoria) — usado por BehaviorService.category_habits."""
        side_type = AccountType.EXPENSE if kind == TransactionKind.EXPENSE else AccountType.INCOME
        return await self._ledger.sum_income_or_expense_by_month_and_category(user_id, side_type, start, end)
