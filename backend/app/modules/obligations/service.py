import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.obligations.domain import ObligationStatus, RecurrenceFrequency, generate_due_dates
from app.modules.obligations.models import Obligation, RecurringRule
from app.modules.obligations.repository import ObligationRepository, RecurringRuleRepository


class ObligationService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._rules = RecurringRuleRepository(session)
        self._obligations = ObligationRepository(session)
        self._ledger = LedgerService(session)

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
    ) -> RecurringRule:
        # A1: ao contrário de create_obligation (que valida as duas contas
        # na hora, via _post_accrual -> LedgerService.post_entry), uma regra
        # recorrente não posta nada no razão até a primeira ocorrência ser
        # gerada — sem checar aqui, um usuário A conseguia criar uma regra
        # apontando para uma conta de B (201 aceito) e só descobriríamos o
        # problema (ou nem isso) quando a primeira ocorrência fosse gerada.
        await self._ledger.get_account(user_id, expense_account_id)
        await self._ledger.get_account(user_id, liability_account_id)

        rule = RecurringRule(
            user_id=user_id,
            name=name,
            amount=amount,
            frequency=frequency,
            start_date=start_date,
            end_date=end_date,
            expense_account_id=expense_account_id,
            liability_account_id=liability_account_id,
        )
        self._rules.add(rule)
        await self._db.flush()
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
    ) -> Obligation:
        journal_entry_id = await self._post_accrual(
            user_id, name, amount, due_date, expense_account_id, liability_account_id, currency
        )
        obligation = Obligation(
            user_id=user_id,
            name=name,
            amount=amount,
            due_date=due_date,
            expense_account_id=expense_account_id,
            liability_account_id=liability_account_id,
            journal_entry_id=journal_entry_id,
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
