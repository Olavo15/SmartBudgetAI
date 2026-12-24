import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.accounts.domain import AccountType, normal_balance_sign
from app.modules.accounts.models import Account, JournalEntry, JournalLine


class AccountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, account_id: uuid.UUID) -> Account | None:
        result = await self._session.execute(select(Account).where(Account.id == account_id))
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Account]:
        result = await self._session.execute(
            select(Account).where(Account.user_id == user_id).order_by(Account.created_at)
        )
        return list(result.scalars().all())

    async def get_by_name_and_type(
        self, user_id: uuid.UUID, name: str, account_type: AccountType
    ) -> Account | None:
        result = await self._session.execute(
            select(Account).where(
                Account.user_id == user_id, Account.name == name, Account.type == account_type
            )
        )
        return result.scalar_one_or_none()

    def add(self, account: Account) -> None:
        self._session.add(account)

    async def delete(self, account: Account) -> None:
        await self._session.delete(account)

    async def has_any_journal_line(self, account_id: uuid.UUID) -> bool:
        result = await self._session.execute(
            select(JournalLine.id).where(JournalLine.account_id == account_id).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def is_referenced_by_card(self, account_id: uuid.UUID) -> bool:
        """`credit_cards.liability_account_id` não gera `journal_line` até a
        primeira compra (ver CardService.register_purchase) — por isso
        `has_any_journal_line` sozinho não pega um cartão recém-criado sem
        compras. Import local para evitar import circular entre os módulos
        accounts e cards (cards já importa accounts.service)."""
        from app.modules.cards.models import CreditCard

        result = await self._session.execute(
            select(CreditCard.id).where(CreditCard.liability_account_id == account_id).limit(1)
        )
        return result.scalar_one_or_none() is not None


class JournalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_entry(self, entry: JournalEntry) -> None:
        self._session.add(entry)

    async def delete_entry(self, entry: JournalEntry) -> None:
        await self._session.delete(entry)

    async def earliest_entry_date(self, user_id: uuid.UUID) -> date | None:
        """U5: data do primeiro lançamento do usuário — usada para não tratar
        meses ANTES de o usuário começar a usar o app como "mês de renda
        zero" nas médias de previsão e hábitos de consumo."""
        result = await self._session.execute(
            select(func.min(JournalEntry.occurred_on)).where(JournalEntry.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_entry(self, entry_id: uuid.UUID) -> JournalEntry | None:
        result = await self._session.execute(
            select(JournalEntry)
            .options(selectinload(JournalEntry.lines))
            .where(JournalEntry.id == entry_id)
        )
        return result.scalar_one_or_none()

    async def has_been_reversed(self, entry_id: uuid.UUID) -> bool:
        """A19: um lançamento só pode ser estornado uma vez — sem isso,
        chamar `/ledger/entries/{id}/reverse` (ou qualquer fluxo interno)
        repetidas vezes gravava um estorno novo a cada chamada, dobrando o
        efeito do estorno no razão a cada tentativa."""
        result = await self._session.execute(
            select(JournalEntry.id).where(JournalEntry.reverses_entry_id == entry_id).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def is_owned_by_another_module(self, entry_id: uuid.UUID) -> bool:
        """A19: lançamentos de compra de cartão, obrigação, dívida ou
        pagamento têm seu próprio fluxo de estorno (CardService.
        reverse_purchase, etc.), que também atualiza o estado do módulo
        dono (ex.: CardPurchase.is_reversed) — estornar por aqui, pela rota
        genérica de /ledger/entries, deixaria esse estado dessincronizado
        do razão (o razão mostraria estornado, mas a tela do cartão
        continuaria mostrando a compra como ativa). Imports locais para
        evitar import circular (esses módulos já importam accounts.service)."""
        from app.modules.cards.models import CardPurchase
        from app.modules.obligations.models import Obligation
        from app.modules.payments.models import Payment
        from app.modules.transactions.models import Transaction

        for model in (CardPurchase, Obligation, Payment, Transaction):
            result = await self._session.execute(
                select(model.id).where(model.journal_entry_id == entry_id).limit(1)
            )
            if result.scalar_one_or_none() is not None:
                return True
        return False

    async def sum_amounts_by_account_for_user(self, user_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
        """Soma de todas as linhas por conta num único round-trip — usado para
        calcular o saldo de todas as contas de um usuário de uma vez, em vez
        de uma query por conta.

        A15: soma TUDO, sem filtrar por data — cadastrar 12 meses de aluguel
        futuro (ou uma dívida antiga) desconta o principal/as parcelas
        inteiras do patrimônio de HOJE. Use `sum_amounts_by_account_for_user_as_of`
        para o saldo "agora" (ver DashboardService._net_worth); este método
        só deveria servir para quem realmente quer o saldo completo (sem
        corte de data), não para o patrimônio líquido atual."""
        result = await self._session.execute(
            select(JournalLine.account_id, func.coalesce(func.sum(JournalLine.amount), 0))
            .join(Account, JournalLine.account_id == Account.id)
            .where(Account.user_id == user_id)
            .group_by(JournalLine.account_id)
        )
        return {account_id: Decimal(total) for account_id, total in result.all()}

    async def sum_amounts_by_account_for_user_as_of(
        self, user_id: uuid.UUID, as_of: date
    ) -> dict[uuid.UUID, Decimal]:
        """Mesma agregação de `sum_amounts_by_account_for_user`, mas só com
        lançamentos até `as_of` (inclusive) — ver A15."""
        result = await self._session.execute(
            select(JournalLine.account_id, func.coalesce(func.sum(JournalLine.amount), 0))
            .select_from(JournalLine)
            .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(Account.user_id == user_id, JournalEntry.occurred_on <= as_of)
            .group_by(JournalLine.account_id)
        )
        return {account_id: Decimal(total) for account_id, total in result.all()}

    async def sum_amount_for_account(self, account_id: uuid.UUID) -> Decimal:
        result = await self._session.execute(
            select(func.coalesce(func.sum(JournalLine.amount), 0)).where(
                JournalLine.account_id == account_id
            )
        )
        return Decimal(result.scalar_one())

    async def sum_amount_for_account_as_of(self, account_id: uuid.UUID, as_of: date) -> Decimal:
        result = await self._session.execute(
            select(func.coalesce(func.sum(JournalLine.amount), 0))
            .select_from(JournalLine)
            .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
            .where(JournalLine.account_id == account_id, JournalEntry.occurred_on <= as_of)
        )
        return Decimal(result.scalar_one())

    async def sum_signed_amount_by_account_type(
        self, user_id: uuid.UUID, account_type: AccountType, start: date, end: date
    ) -> Decimal:
        """Soma direto do razão (não da tabela `transactions`): compras de
        cartão, obrigações e juros de dívida postam `JournalLine` igual a
        qualquer lançamento manual, mas NUNCA criam uma linha em
        `transactions` (só `TransactionService.record_expense/income/
        transfer` o faz). Qualquer agregado que partisse de `transactions`
        ignorava 100% desses gastos — o patrimônio líquido ficava certo
        (ele já soma o razão todo), mas "despesas do mês" no painel, o
        alerta de fechamento de mês, a previsão e a avaliação de acurácia
        mostravam valores subestimados ou zerados. Usado para o total sem
        filtro de categoria; ver `sum_signed_amount_by_category` para o
        total POR categoria (BL-06), que inclui compra de cartão,
        obrigação e regra recorrente.

        Soma COM SINAL, não `abs()`: um estorno (`LedgerService.reverse_entry`)
        posta a mesma conta com o sinal invertido — somar `abs()` dos dois
        lados faz o estorno ENGROSSAR o total em vez de anulá-lo (bug real
        já em produção: compra de R$300 + estorno virava R$600 de despesa em
        vez de R$0). A soma correta pede o sinal de volta multiplicando pelo
        sinal normal da conta (`normal_balance_sign` — EXPENSE é devedora,
        sinal +1; INCOME é credora, sinal -1, porque a perna de receita é
        lançada negativa pelos três criadores de lançamento)."""
        result = await self._session.execute(
            select(func.coalesce(func.sum(JournalLine.amount), 0))
            .select_from(JournalLine)
            .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(
                JournalEntry.user_id == user_id,
                Account.type == account_type,
                JournalEntry.occurred_on >= start,
                JournalEntry.occurred_on < end,
            )
        )
        return normal_balance_sign(account_type) * Decimal(result.scalar_one())

    async def sum_signed_amount_by_category(
        self, user_id: uuid.UUID, account_type: AccountType, start: date, end: date
    ) -> dict[uuid.UUID | None, Decimal]:
        """BL-06: mesma soma COM SINAL de `sum_signed_amount_by_account_type`
        (ver lá o porquê do sinal), agregada por `JournalEntry.category_id`
        — fonte única de "gasto por categoria" que também inclui compra de
        cartão, obrigação e regra recorrente (ver TransactionService.
        monthly_amounts_by_category). A chave `None` é o total SEM
        categoria."""
        sign = normal_balance_sign(account_type)
        result = await self._session.execute(
            select(JournalEntry.category_id, func.coalesce(func.sum(JournalLine.amount), 0))
            .select_from(JournalLine)
            .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(
                JournalEntry.user_id == user_id,
                Account.type == account_type,
                JournalEntry.occurred_on >= start,
                JournalEntry.occurred_on < end,
            )
            .group_by(JournalEntry.category_id)
        )
        return {category_id: sign * Decimal(total) for category_id, total in result.all()}

    async def sum_signed_amount_by_month_and_category(
        self, user_id: uuid.UUID, account_type: AccountType, start: date, end: date
    ) -> dict[tuple[date, uuid.UUID | None], Decimal]:
        """Mesma agregação de `sum_signed_amount_by_category`, mas por (mês,
        categoria) — usado por BehaviorService.category_habits."""
        sign = normal_balance_sign(account_type)
        month_start = func.date_trunc("month", JournalEntry.occurred_on).label("month_start")
        result = await self._session.execute(
            select(month_start, JournalEntry.category_id, func.coalesce(func.sum(JournalLine.amount), 0))
            .select_from(JournalLine)
            .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
            .join(Account, JournalLine.account_id == Account.id)
            .where(
                JournalEntry.user_id == user_id,
                Account.type == account_type,
                JournalEntry.occurred_on >= start,
                JournalEntry.occurred_on < end,
            )
            .group_by(month_start, JournalEntry.category_id)
        )
        return {
            (bucket.date(), category_id): sign * Decimal(total) for bucket, category_id, total in result.all()
        }
