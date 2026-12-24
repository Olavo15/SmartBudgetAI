import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.domain import (
    AccountType,
    InvalidLineError,
    LineInput,
    UnbalancedEntryError,
    account_balance,
    normal_balance_sign,
    validate_entry_lines,
)
from app.modules.accounts.models import Account, JournalEntry, JournalLine
from app.modules.accounts.repository import AccountRepository, JournalRepository


OPENING_BALANCE_ACCOUNT_NAME = "Patrimônio inicial"


@dataclass(frozen=True)
class PostedLine:
    account_id: uuid.UUID
    amount: Decimal
    currency: str = "BRL"


class LedgerService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._accounts = AccountRepository(session)
        self._journal = JournalRepository(session)

    async def create_account(
        self,
        user_id: uuid.UUID,
        name: str,
        type_: AccountType,
        currency: str = "BRL",
        initial_balance: Decimal | None = None,
    ) -> Account:
        account = Account(user_id=user_id, name=name, type=type_, currency=currency)
        self._accounts.add(account)
        await self._db.flush()

        # B10 (ponto 3): "Quanto você tem hoje?" — sem isso, uma conta nova
        # sempre nascia com saldo zero, e o primeiro gasto registrado nela
        # deixava o patrimônio líquido artificialmente negativo (o saldo
        # real que já existia antes do app nunca entrava na contabilidade).
        if initial_balance is not None and initial_balance != 0:
            equity_account = await self.get_or_create_opening_balance_account(user_id, currency)
            sign = normal_balance_sign(type_)
            await self.post_entry(
                user_id,
                "Saldo inicial",
                date.today(),
                lines=[
                    PostedLine(account.id, sign * initial_balance, currency),
                    PostedLine(equity_account.id, -sign * initial_balance, currency),
                ],
            )
        return account

    async def get_or_create_opening_balance_account(self, user_id: uuid.UUID, currency: str) -> Account:
        """Pública (não só uso interno de create_account): A15 reaproveita
        para "dívida já existente" (DebtService.create_debt), com o mesmo
        raciocínio de "Quanto você tem hoje?" — um passivo que já existia
        antes de começar a usar o app não é dinheiro novo entrando em caixa.

        D5: o nome inclui a moeda fora de BRL — sem isso, a conta de
        patrimônio inicial em BRL (a primeira a existir, quase sempre) era
        devolvida também para uma conta nova em outra moeda, e o lançamento
        seguinte quebraria a checagem de moeda de `post_entry` (ou, antes
        dela existir, misturava moedas nessa conta de patrimônio em
        silêncio)."""
        name = OPENING_BALANCE_ACCOUNT_NAME if currency == "BRL" else f"{OPENING_BALANCE_ACCOUNT_NAME} ({currency})"
        existing = await self._accounts.get_by_name_and_type(user_id, name, AccountType.EQUITY)
        if existing is not None:
            return existing
        account = Account(user_id=user_id, name=name, type=AccountType.EQUITY, currency=currency)
        self._accounts.add(account)
        await self._db.flush()
        return account

    async def list_accounts(self, user_id: uuid.UUID) -> list[Account]:
        return await self._accounts.list_for_user(user_id)

    async def list_accounts_with_balance(self, user_id: uuid.UUID) -> list[tuple[Account, Decimal]]:
        """A16: usada por `GET /accounts` para incluir o saldo de cada conta
        na mesma resposta — uma única query agregada (`get_balances_as_of`),
        em vez da tela precisar de uma chamada `GET /accounts/{id}/balance`
        por conta. "De hoje" (A15), igual ao resto do painel."""
        accounts = await self.list_accounts(user_id)
        balances = await self.get_balances_as_of(user_id, date.today())
        return [(account, balances.get(account.id, Decimal("0"))) for account in accounts]

    async def get_account(self, user_id: uuid.UUID, account_id: uuid.UUID) -> Account:
        account = await self._accounts.get_by_id(account_id)
        if account is None:
            raise NotFoundError("Conta não encontrada.")
        if account.user_id != user_id:
            raise ForbiddenError("Conta não pertence ao usuário.")
        return account

    async def update_account(
        self,
        user_id: uuid.UUID,
        account_id: uuid.UUID,
        name: str | None = None,
        is_active: bool | None = None,
    ) -> Account:
        account = await self.get_account(user_id, account_id)
        if name is not None:
            account.name = name
        if is_active is not None:
            account.is_active = is_active
        await self._db.flush()
        return account

    async def delete_account(self, user_id: uuid.UUID, account_id: uuid.UUID) -> None:
        account = await self.get_account(user_id, account_id)
        if await self._accounts.has_any_journal_line(account_id):
            raise ConflictError(
                "Esta conta já tem lançamentos e não pode ser excluída. Arquive-a em vez de excluir."
            )
        if await self._accounts.is_referenced_by_card(account_id):
            # Checagem proativa (não reativa a IntegrityError): uma conta de
            # passivo vinculada a um cartão de crédito não tem nenhum
            # journal_line até a primeira compra — `credit_cards` não posta
            # lançamento na criação, só `CardService.register_purchase` o
            # faz (diferente de debts/obligations/payments, que já postam
            # na criação e por isso já são cobertos por
            # `has_any_journal_line`). Sem esta checagem, a exclusão
            # quebraria a FK de `credit_cards.liability_account_id` com um
            # erro de banco cru em vez de um ConflictError legível.
            raise ConflictError(
                "Esta conta está vinculada a um cartão de crédito e não pode ser excluída. "
                "Arquive-a em vez de excluir."
            )
        await self._accounts.delete(account)
        await self._db.flush()

    async def post_entry(
        self,
        user_id: uuid.UUID,
        description: str,
        occurred_on: date,
        lines: list[PostedLine],
        category_id: uuid.UUID | None = None,
    ) -> JournalEntry:
        domain_lines: list[LineInput] = []
        for line in lines:
            account = await self.get_account(user_id, line.account_id)
            # D5: nenhuma validação impedia lançar uma despesa em USD contra
            # uma conta em BRL — o patrimônio líquido e o total de despesas
            # passavam a somar moedas diferentes como se fossem a mesma
            # unidade. Sem conversão de câmbio implementada, a única opção
            # segura é recusar o lançamento quando a moeda informada não é
            # exatamente a moeda cadastrada da conta.
            if line.currency != account.currency:
                raise ValidationAppError(
                    f'A conta "{account.name}" é em {account.currency}, mas o lançamento foi '
                    f"enviado em {line.currency}."
                )
            domain_lines.append(
                LineInput(
                    account_id=line.account_id,
                    account_type=AccountType(account.type),
                    amount=line.amount,
                    currency=line.currency,
                )
            )

        try:
            validate_entry_lines(domain_lines)
        except (InvalidLineError, UnbalancedEntryError) as exc:
            raise ValidationAppError(str(exc)) from exc

        entry = JournalEntry(
            user_id=user_id, description=description, occurred_on=occurred_on, category_id=category_id
        )
        entry.lines = [
            JournalLine(account_id=line.account_id, user_id=user_id, amount=line.amount, currency=line.currency)
            for line in lines
        ]
        self._journal.add_entry(entry)
        await self._db.flush()
        return entry

    async def reverse_entry(self, user_id: uuid.UUID, entry_id: uuid.UUID) -> JournalEntry:
        """Rota genérica de estorno (ver accounts/routes.py), só para
        lançamentos SEM dono de módulo — criados via `POST /ledger/entries`.
        Lançamentos de compra de cartão, obrigação ou pagamento têm seu
        próprio fluxo de estorno (ver `reverse_entry_for_module`, usado por
        CardService.reverse_purchase etc.), que também atualiza o estado do
        módulo dono; estornar um lançamento desses por aqui deixaria esse
        estado dessincronizado do razão (A19)."""
        if await self._journal.is_owned_by_another_module(entry_id):
            raise ValidationAppError(
                "Este lançamento pertence a outro módulo (compra de cartão, obrigação ou "
                "pagamento) e não pode ser estornado por aqui — use a opção de estorno da "
                "própria tela de origem."
            )
        return await self.reverse_entry_for_module(user_id, entry_id)

    async def reverse_entry_for_module(self, user_id: uuid.UUID, entry_id: uuid.UUID) -> JournalEntry:
        """Usado pelos fluxos de estorno PRÓPRIOS de cada módulo dono (ex.:
        CardService.reverse_purchase, ObligationService) — pula a checagem
        de posse de `reverse_entry` (o próprio chamador É o dono legítimo),
        mas ainda recusa estornar um lançamento que já foi estornado antes
        (A19): sem isso, chamar o estorno duas vezes (ex.: um clique duplo,
        ou uma corrida entre duas requisições) dobrava o efeito no razão a
        cada tentativa, em vez de falhar na segunda."""
        original = await self._journal.get_entry(entry_id)
        if original is None:
            raise NotFoundError("Lançamento não encontrado.")
        if original.user_id != user_id:
            raise ForbiddenError("Lançamento não pertence ao usuário.")
        if await self._journal.has_been_reversed(entry_id):
            raise ConflictError("Este lançamento já foi estornado.")

        reversal = JournalEntry(
            user_id=user_id,
            description=f"Estorno: {original.description}",
            occurred_on=original.occurred_on,
            reverses_entry_id=original.id,
            # BL-06: copia a categoria do lançamento original — sem isto, o
            # estorno (sinal invertido, mas SEM categoria) engrossava o
            # total "Sem categoria" em vez de simplesmente anular o gasto
            # categorizado original.
            category_id=original.category_id,
        )
        reversal.lines = [
            JournalLine(account_id=line.account_id, user_id=user_id, amount=-line.amount, currency=line.currency)
            for line in original.lines
        ]
        self._journal.add_entry(reversal)
        await self._db.flush()
        return reversal

    async def get_balance(self, user_id: uuid.UUID, account_id: uuid.UUID) -> Decimal:
        account = await self.get_account(user_id, account_id)
        total = await self._journal.sum_amount_for_account(account_id)
        return account_balance(AccountType(account.type), [total])

    async def get_balances(self, user_id: uuid.UUID) -> dict[uuid.UUID, Decimal]:
        """Saldo de todas as contas do usuário numa única query agregada,
        em vez de uma consulta de saldo por conta.

        A15: soma TUDO, sem corte de data — usar `get_balances_as_of` para
        o patrimônio líquido "de hoje" (ver DashboardService._net_worth)."""
        accounts = await self.list_accounts(user_id)
        sums = await self._journal.sum_amounts_by_account_for_user(user_id)
        return {
            account.id: account_balance(AccountType(account.type), [sums.get(account.id, Decimal("0"))])
            for account in accounts
        }

    async def get_balances_as_of(self, user_id: uuid.UUID, as_of: date) -> dict[uuid.UUID, Decimal]:
        """Mesma agregação de `get_balances`, mas só com lançamentos até
        `as_of` (inclusive) — sem isto, cadastrar obrigações/dívidas com
        vencimento no futuro (ex.: 12 meses de aluguel de uma vez) descontava
        o valor inteiro do patrimônio líquido de HOJE (A15), e o painel
        passava a divergir de `net_worth_history` (que já filtra por data
        via `get_balance_as_of`, conta por conta)."""
        accounts = await self.list_accounts(user_id)
        sums = await self._journal.sum_amounts_by_account_for_user_as_of(user_id, as_of)
        return {
            account.id: account_balance(AccountType(account.type), [sums.get(account.id, Decimal("0"))])
            for account in accounts
        }

    async def assert_account_active(self, user_id: uuid.UUID, account_id: uuid.UUID) -> Account:
        """U13: uma conta arquivada continuava aceitando lançamentos novos —
        a tela só deixa de OFERECER contas arquivadas em alguns formulários,
        sem nenhuma validação do lado do servidor. Usado só em fluxos que
        criam lançamento NOVO (ex.: TransactionService.record_expense) —
        não em estornos, que precisam continuar postando contra as MESMAS
        contas do lançamento original mesmo que tenham sido arquivadas
        depois."""
        account = await self.get_account(user_id, account_id)
        if not account.is_active:
            raise ValidationAppError(f'A conta "{account.name}" está arquivada e não aceita novos lançamentos.')
        return account

    async def earliest_activity_month(self, user_id: uuid.UUID) -> date | None:
        """U5: mês (primeiro dia) do primeiro lançamento do usuário, ou
        `None` se ainda não houver nenhum."""
        earliest = await self._journal.earliest_entry_date(user_id)
        return earliest.replace(day=1) if earliest is not None else None

    async def get_balance_as_of(self, user_id: uuid.UUID, account_id: uuid.UUID, as_of: date) -> Decimal:
        account = await self.get_account(user_id, account_id)
        total = await self._journal.sum_amount_for_account_as_of(account_id, as_of)
        return account_balance(AccountType(account.type), [total])

    async def sum_income_or_expense(
        self, user_id: uuid.UUID, account_type: AccountType, start: date, end: date
    ) -> Decimal:
        """Total de receita/despesa direto do razão no período [start, end) —
        inclui compras de cartão, obrigações e juros de dívida, que não
        passam pela tabela `transactions` (ver
        JournalRepository.sum_signed_amount_by_account_type). Soma com sinal,
        já convertida para um valor positivo normal — um estorno dentro do
        período se anula corretamente, em vez de somar em dobro."""
        return await self._journal.sum_signed_amount_by_account_type(user_id, account_type, start, end)

    async def sum_income_or_expense_by_category(
        self, user_id: uuid.UUID, account_type: AccountType, start: date, end: date
    ) -> dict[uuid.UUID | None, Decimal]:
        """BL-06: mesma soma de `sum_income_or_expense`, mas agregada por
        categoria direto do razão (`JournalEntry.category_id`) — ao
        contrário de somar a partir da tabela `transactions` (que nunca vê
        compra de cartão, obrigação ou regra recorrente), inclui qualquer
        lançamento categorizado, não só os criados manualmente. A chave
        `None` agrupa o gasto SEM categoria (ver CategorySpend "Sem
        categoria")."""
        return await self._journal.sum_signed_amount_by_category(user_id, account_type, start, end)

    async def sum_income_or_expense_by_month_and_category(
        self, user_id: uuid.UUID, account_type: AccountType, start: date, end: date
    ) -> dict[tuple[date, uuid.UUID | None], Decimal]:
        """BL-06: mesma agregação de `sum_income_or_expense_by_category`,
        mas por (mês, categoria) — usado por BehaviorService.category_habits."""
        return await self._journal.sum_signed_amount_by_month_and_category(user_id, account_type, start, end)

    async def get_entry(self, user_id: uuid.UUID, entry_id: uuid.UUID) -> JournalEntry:
        entry = await self._journal.get_entry(entry_id)
        if entry is None:
            raise NotFoundError("Lançamento não encontrado.")
        if entry.user_id != user_id:
            raise ForbiddenError("Lançamento não pertence ao usuário.")
        return entry

    async def has_been_reversed(self, entry_id: uuid.UUID) -> bool:
        """A19: usado por quem precisa checar ANTES de apagar um lançamento
        (ver TransactionService.delete_transaction) — apagar um lançamento
        que já foi estornado quebra a FK de `reverses_entry_id` (o estorno
        continua apontando para um lançamento que não existe mais)."""
        return await self._journal.has_been_reversed(entry_id)

    async def delete_entry(self, entry: JournalEntry) -> None:
        """Remove um lançamento e suas linhas (cascade) — chamado só por fluxos
        que já verificaram a posse do lançamento (ex.: exclusão de transação)."""
        await self._journal.delete_entry(entry)
        await self._db.flush()
