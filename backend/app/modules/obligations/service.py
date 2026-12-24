import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.obligations.domain import ObligationStatus, RecurrenceFrequency, generate_due_dates
from app.modules.obligations.models import Obligation, RecurringRule
from app.modules.obligations.repository import ObligationRepository, RecurringRuleRepository
from app.modules.transactions.repository import CategoryRepository


class ObligationService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._rules = RecurringRuleRepository(session)
        self._obligations = ObligationRepository(session)
        self._ledger = LedgerService(session)
        self._categories = CategoryRepository(session)

    async def _assert_owned_category(self, user_id: uuid.UUID, category_id: uuid.UUID | None) -> None:
        # BL-06: sem categoria, obrigação e regra recorrente nunca contavam
        # no orçamento da categoria (ver TransactionService.monthly_amount).
        if category_id is None:
            return
        category = await self._categories.get_by_id(category_id)
        if category is None:
            raise NotFoundError("Categoria não encontrada.")
        if category.user_id != user_id:
            raise ForbiddenError("Categoria não pertence ao usuário.")

    async def create_rule(
        self,
        user_id: uuid.UUID,
        name: str,
        amount: Decimal,
        frequency: RecurrenceFrequency,
        start_date: date,
        expense_account_id: uuid.UUID,
        liability_account_id: uuid.UUID,
        end_date: date | None = None,
        currency: str = "BRL",
        category_id: uuid.UUID | None = None,
    ) -> RecurringRule:
        # A1: ao contrário de create_obligation (que valida as duas contas
        # na hora, via _post_accrual -> LedgerService.post_entry), uma regra
        # recorrente não posta nada no razão até a primeira ocorrência ser
        # gerada — sem checar aqui, um usuário A conseguia criar uma regra
        # apontando para uma conta de B (201 aceito) e só descobriríamos o
        # problema (ou nem isso) quando a primeira ocorrência fosse gerada.
        await self._ledger.get_account(user_id, expense_account_id)
        await self._ledger.get_account(user_id, liability_account_id)
        await self._assert_owned_category(user_id, category_id)

        rule = RecurringRule(
            user_id=user_id,
            name=name,
            amount=amount,
            frequency=frequency,
            start_date=start_date,
            end_date=end_date,
            expense_account_id=expense_account_id,
            liability_account_id=liability_account_id,
            category_id=category_id,
        )
        self._rules.add(rule)
        await self._db.flush()

        # BL-05: gera a primeira ocorrência na MESMA transação — antes, a
        # tela fazia duas chamadas HTTP separadas (criar regra, depois
        # gerar ocorrências). Se a segunda falhasse (ex.: queda de rede),
        # a pessoa via a regra sem nenhuma conta visível, tentava de novo
        # e acabava com duas regras idênticas rodando para sempre (o job
        # diário nunca para de gerar ocorrências de uma regra).
        await self.generate_occurrences(user_id, rule.id, start_date, currency)
        return rule

    async def _post_accrual(
        self,
        user_id: uuid.UUID,
        name: str,
        amount: Decimal,
        due_date: date,
        expense_account_id: uuid.UUID,
        liability_account_id: uuid.UUID,
        currency: str,
        category_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        # Obrigação reconhece despesa e passivo no momento em que é assumida;
        # o pagamento (módulo Payments) reduz caixa e passivo sem duplicar a despesa.
        entry = await self._ledger.post_entry(
            user_id,
            name,
            due_date,
            lines=[
                PostedLine(expense_account_id, amount, currency),
                PostedLine(liability_account_id, -amount, currency),
            ],
            category_id=category_id,
        )
        return entry.id

    async def create_obligation(
        self,
        user_id: uuid.UUID,
        name: str,
        amount: Decimal,
        due_date: date,
        expense_account_id: uuid.UUID,
        liability_account_id: uuid.UUID,
        currency: str = "BRL",
        category_id: uuid.UUID | None = None,
    ) -> Obligation:
        await self._assert_owned_category(user_id, category_id)
        journal_entry_id = await self._post_accrual(
            user_id, name, amount, due_date, expense_account_id, liability_account_id, currency, category_id
        )
        obligation = Obligation(
            user_id=user_id,
            name=name,
            amount=amount,
            due_date=due_date,
            expense_account_id=expense_account_id,
            liability_account_id=liability_account_id,
            journal_entry_id=journal_entry_id,
            category_id=category_id,
        )
        self._obligations.add(obligation)
        await self._db.flush()
        return obligation

    async def generate_occurrences(
        self, user_id: uuid.UUID, rule_id: uuid.UUID, up_to: date, currency: str = "BRL"
    ) -> list[Obligation]:
        rule = await self._rules.get_by_id(rule_id)
        if rule is None:
            raise NotFoundError("Regra recorrente não encontrada.")
        if rule.user_id != user_id:
            raise ForbiddenError("Regra recorrente não pertence ao usuário.")

        candidate_dates = generate_due_dates(rule.start_date, rule.frequency, up_to, rule.end_date)
        existing = await self._obligations.existing_due_dates_for_rule(rule.id)

        created: list[Obligation] = []
        for due_date in candidate_dates:
            if due_date in existing:
                continue
            journal_entry_id = await self._post_accrual(
                user_id,
                rule.name,
                rule.amount,
                due_date,
                rule.expense_account_id,
                rule.liability_account_id,
                currency,
                rule.category_id,
            )
            obligation = Obligation(
                user_id=user_id,
                name=rule.name,
                amount=rule.amount,
                due_date=due_date,
                recurring_rule_id=rule.id,
                expense_account_id=rule.expense_account_id,
                liability_account_id=rule.liability_account_id,
                journal_entry_id=journal_entry_id,
                category_id=rule.category_id,
            )
            self._obligations.add(obligation)
            created.append(obligation)

        await self._db.flush()
        return created

    async def generate_due_occurrences_for_user(
        self, user_id: uuid.UUID, up_to: date, currency: str = "BRL"
    ) -> list[Obligation]:
        """Gera as ocorrências pendentes de TODAS as regras recorrentes do
        usuário até `up_to` — usado pelo job diário (ver app/scheduler.py)
        para que "Conta a pagar (mensal)" não dependa de alguém abrir a
        tela e clicar em gerar manualmente a cada mês."""
        rules = await self._rules.list_for_user(user_id)
        created: list[Obligation] = []
        for rule in rules:
            created.extend(await self.generate_occurrences(user_id, rule.id, up_to, currency))
        return created

    async def list_obligations(self, user_id: uuid.UUID) -> list[Obligation]:
        return await self._obligations.list_for_user(user_id)

    async def get_obligation(self, user_id: uuid.UUID, obligation_id: uuid.UUID) -> Obligation:
        obligation = await self._obligations.get_by_id(obligation_id)
        if obligation is None:
            raise NotFoundError("Obrigação não encontrada.")
        if obligation.user_id != user_id:
            raise ForbiddenError("Obrigação não pertence ao usuário.")
        return obligation

    async def get_obligation_for_update(self, user_id: uuid.UUID, obligation_id: uuid.UUID) -> Obligation:
        """Mesma checagem de `get_obligation`, mas travando a linha (ver
        ObligationRepository.get_by_id_for_update) — usado nos caminhos que
        decidem se a obrigação pode ser paga/cancelada (A2)."""
        obligation = await self._obligations.get_by_id_for_update(obligation_id)
        if obligation is None:
            raise NotFoundError("Obrigação não encontrada.")
        if obligation.user_id != user_id:
            raise ForbiddenError("Obrigação não pertence ao usuário.")
        return obligation

    async def mark_paid(self, user_id: uuid.UUID, obligation_id: uuid.UUID) -> Obligation:
        """Chamado pelo módulo Payments quando a alocação cobre o valor total. Não exposto como rota própria."""
        obligation = await self.get_obligation(user_id, obligation_id)
        if obligation.status == ObligationStatus.CANCELED:
            raise ValidationAppError("Obrigação cancelada não pode ser paga.")
        obligation.status = ObligationStatus.PAID
        await self._db.flush()
        return obligation

    async def cancel(self, user_id: uuid.UUID, obligation_id: uuid.UUID) -> Obligation:
        obligation = await self.get_obligation_for_update(user_id, obligation_id)
        if obligation.status == ObligationStatus.PAID:
            raise ValidationAppError("Obrigação paga não pode ser cancelada.")
        if obligation.status != ObligationStatus.CANCELED:
            # Desfaz o reconhecimento de despesa/passivo feito na criação da
            # obrigação. `reverse_entry_for_module`, não `reverse_entry`: este
            # lançamento tem dono (esta obrigação) — ver A19.
            await self._ledger.reverse_entry_for_module(user_id, obligation.journal_entry_id)
        obligation.status = ObligationStatus.CANCELED
        await self._db.flush()
        return obligation

    async def revert_to_pending(self, user_id: uuid.UUID, obligation_id: uuid.UUID) -> Obligation:
        """Chamado por PaymentService.reverse_payment ao desfazer um
        pagamento. Não exposto como rota própria."""
        obligation = await self.get_obligation_for_update(user_id, obligation_id)
        if obligation.status != ObligationStatus.PAID:
            raise ValidationAppError("Só é possível reverter uma obrigação paga.")
        obligation.status = ObligationStatus.PENDING
        await self._db.flush()
        return obligation

    async def list_rules(self, user_id: uuid.UUID) -> list[RecurringRule]:
        return await self._rules.list_for_user(user_id)

    async def get_rule(self, user_id: uuid.UUID, rule_id: uuid.UUID) -> RecurringRule:
        rule = await self._rules.get_by_id(rule_id)
        if rule is None:
            raise NotFoundError("Regra recorrente não encontrada.")
        if rule.user_id != user_id:
            raise ForbiddenError("Regra recorrente não pertence ao usuário.")
        return rule

    async def get_rule_for_update(self, user_id: uuid.UUID, rule_id: uuid.UUID) -> RecurringRule:
        """Mesma checagem de `get_rule`, mas travando a linha (A2) — usado
        por `update_rule`/`end_rule`."""
        rule = await self._rules.get_by_id_for_update(rule_id)
        if rule is None:
            raise NotFoundError("Regra recorrente não encontrada.")
        if rule.user_id != user_id:
            raise ForbiddenError("Regra recorrente não pertence ao usuário.")
        return rule

    async def update_rule(
        self,
        user_id: uuid.UUID,
        rule_id: uuid.UUID,
        name: str | None = None,
        amount: Decimal | None = None,
        end_date: date | None = None,
    ) -> RecurringRule:
        rule = await self.get_rule_for_update(user_id, rule_id)
        if name is not None:
            rule.name = name
        if amount is not None:
            rule.amount = amount
        if end_date is not None:
            rule.end_date = end_date
        await self._db.flush()
        return rule

    async def end_rule(self, user_id: uuid.UUID, rule_id: uuid.UUID, end_date: date) -> RecurringRule:
        """BL-05: antes, não havia como encerrar uma conta recorrente —
        cancelar uma ocorrência não afetava a regra, e o job diário
        (generate_due_occurrences_for_user) continuava gerando a próxima
        para sempre. Grava `end_date` (a regra para de gerar ocorrências
        depois dela — ver generate_due_dates) e cancela as ocorrências
        futuras que já tinham sido geradas antes deste corte."""
        rule = await self.get_rule_for_update(user_id, rule_id)
        rule.end_date = end_date
        await self._db.flush()

        for occurrence in await self._obligations.list_for_rule(rule.id):
            if occurrence.due_date > end_date and occurrence.status == ObligationStatus.PENDING:
                await self.cancel(user_id, occurrence.id)
        return rule
