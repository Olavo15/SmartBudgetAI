import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.cards.domain import InvoiceStatus
from app.modules.cards.service import CardService
from app.modules.debts.domain import InstallmentStatus as DebtInstallmentStatus
from app.modules.debts.service import DebtService
from app.modules.obligations.domain import ObligationStatus
from app.modules.obligations.service import ObligationService
from app.modules.payments.domain import (
    InvalidAllocationError,
    OverpaymentError,
    PaymentTargetType,
    validate_allocation_amount,
)
from app.modules.payments.models import Payment, PaymentAllocation
from app.modules.payments.repository import PaymentRepository


@dataclass(frozen=True)
class AllocationInput:
    target_type: PaymentTargetType
    target_id: uuid.UUID
    amount: Decimal


class PaymentService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._payments = PaymentRepository(session)
        self._ledger = LedgerService(session)
        self._obligations = ObligationService(session)
        self._debts = DebtService(session)
        self._cards = CardService(session)

    async def _resolve_target_lines(
        self, user_id: uuid.UUID, allocation: AllocationInput, currency: str
    ) -> list[PostedLine]:
        """Valida a alocação contra o saldo devedor do alvo e retorna as linhas de
        débito do passivo (e, quando houver, da despesa de juros) correspondentes."""
        # A2: cada alvo é travado (`FOR UPDATE`) antes de checar o status —
        # sem isto, dois pagamentos concorrentes do MESMO alvo liam
        # "pendente" ao mesmo tempo (antes de qualquer um gravar "pago") e
        # os dois eram aceitos, debitando em dobro. Com a trava, o segundo
        # bloqueia até o primeiro confirmar — e aí já lê o status pago de
        # verdade (ver *_for_update em cada repositório/serviço).
        try:
            if allocation.target_type == PaymentTargetType.OBLIGATION:
                obligation = await self._obligations.get_obligation_for_update(user_id, allocation.target_id)
                if obligation.status == ObligationStatus.PAID:
                    raise ValidationAppError("Obrigação já paga.")
                if obligation.status == ObligationStatus.CANCELED:
                    raise ValidationAppError("Obrigação cancelada não pode ser paga.")
                validate_allocation_amount(allocation.amount, obligation.amount)
                if allocation.amount != obligation.amount:
                    raise ValidationAppError("Pagamento parcial de obrigação não é suportado nesta fase.")
                return [PostedLine(obligation.liability_account_id, allocation.amount, currency)]

            if allocation.target_type == PaymentTargetType.DEBT_INSTALLMENT:
                installment = await self._debts.get_installment_for_update(user_id, allocation.target_id)
                if installment.status == DebtInstallmentStatus.PAID:
                    raise ValidationAppError("Parcela já paga.")
                total_due = installment.principal_component + installment.interest_component
                validate_allocation_amount(allocation.amount, total_due)
                if allocation.amount != total_due:
                    raise ValidationAppError("Pagamento parcial de parcela não é suportado nesta fase.")

                debt = await self._debts.get_debt(user_id, installment.debt_id)
                lines = [PostedLine(debt.liability_account_id, installment.principal_component, currency)]
                if installment.interest_component:
                    lines.append(
                        PostedLine(debt.interest_expense_account_id, installment.interest_component, currency)
                    )
                return lines

            if allocation.target_type == PaymentTargetType.INVOICE:
                invoice, card = await self._cards.get_card_for_invoice_for_update(user_id, allocation.target_id)
                if invoice.status == InvoiceStatus.PAID:
                    raise ValidationAppError("Fatura já paga.")
                outstanding = await self._cards.outstanding_amount_for(invoice)
                validate_allocation_amount(allocation.amount, outstanding)
                if allocation.amount != outstanding:
                    raise ValidationAppError("Pagamento parcial de fatura não é suportado nesta fase.")
                return [PostedLine(card.liability_account_id, allocation.amount, currency)]
        except (OverpaymentError, InvalidAllocationError) as exc:
            # A4: `InvalidAllocationError` (valor alocado <= 0) nunca deveria
            # escapar como 500 — hoje o schema (`Money`, `gt=0`) já barra um
            # valor <= 0 antes de chegar aqui, mas isso é defesa em
            # profundidade contra qualquer chamador futuro que não passe
            # pelo schema (ex.: uso direto do serviço).
            raise ValidationAppError(str(exc)) from exc

        raise ValidationAppError(f"Tipo de alvo desconhecido: {allocation.target_type}.")

    async def register_payment(
        self,
        user_id: uuid.UUID,
        description: str,
        paid_on: date,
        source_account_id: uuid.UUID,
        allocations: list[AllocationInput],
        currency: str = "BRL",
    ) -> Payment:
        if not allocations:
            raise ValidationAppError("Um pagamento precisa de ao menos uma alocação.")

        # A2: alvo repetido no MESMO pedido (ex.: a mesma obrigação duas
        # vezes) pagaria o dobro do que o alvo deve numa única chamada — as
        # travas acima só impedem a corrida ENTRE requisições concorrentes,
        # não duas alocações para o mesmo alvo dentro de uma única lista.
        seen_targets = {(a.target_type, a.target_id) for a in allocations}
        if len(seen_targets) != len(allocations):
            raise ValidationAppError("Um pagamento não pode alocar para o mesmo alvo mais de uma vez.")

        # B3: sem isto, a tela (que oferece as quatro contas — inclusive a
        # de passivo do próprio cartão e as de receita/despesa — em "Pagar
        # fatura") conseguia debitar o pagamento de uma conta que não é
        # dinheiro de verdade, deixando o razão com um lançamento sem
        # sentido econômico.
        source_account = await self._ledger.get_account(user_id, source_account_id)
        if source_account.type != AccountType.ASSET:
            raise ValidationAppError("A conta de origem do pagamento precisa ser do tipo ativo (ex.: conta corrente).")

        target_lines: list[PostedLine] = []
        for allocation in allocations:
            target_lines.extend(await self._resolve_target_lines(user_id, allocation, currency))

        total_amount = sum((allocation.amount for allocation in allocations), Decimal("0"))

        entry = await self._ledger.post_entry(
            user_id,
            description,
            paid_on,
            lines=[PostedLine(source_account_id, -total_amount, currency), *target_lines],
        )

        payment = Payment(
            user_id=user_id,
            source_account_id=source_account_id,
            journal_entry_id=entry.id,
            description=description,
            paid_on=paid_on,
            total_amount=total_amount,
        )
        payment.allocations = [
            PaymentAllocation(
                target_type=allocation.target_type,
                target_id=allocation.target_id,
                amount=allocation.amount,
            )
            for allocation in allocations
        ]
        self._payments.add(payment)
        await self._db.flush()

        for allocation in allocations:
            if allocation.target_type == PaymentTargetType.OBLIGATION:
                await self._obligations.mark_paid(user_id, allocation.target_id)
            elif allocation.target_type == PaymentTargetType.DEBT_INSTALLMENT:
                await self._debts.mark_installment_paid(user_id, allocation.target_id)
            elif allocation.target_type == PaymentTargetType.INVOICE:
                await self._cards.mark_invoice_paid(user_id, allocation.target_id, payment.id)

        await self._db.flush()
        return payment

    async def list_payments(
        self, user_id: uuid.UUID, before: tuple[date, uuid.UUID] | None = None, limit: int | None = None
    ) -> list[Payment]:
        return await self._payments.list_for_user(user_id, before=before, limit=limit)

    async def reverse_payment(self, user_id: uuid.UUID, payment_id: uuid.UUID) -> Payment:
        """BL-04: um pagamento registrado com o valor errado (ou na conta
        errada) não tinha como ser desfeito — o estorno genérico
        (accounts/routes.py) recusa lançamentos com dono de módulo."""
        payment = await self._payments.get_by_id_for_update(payment_id)
        if payment is None:
            raise NotFoundError("Pagamento não encontrado.")
        if payment.user_id != user_id:
            raise ForbiddenError("Pagamento não pertence ao usuário.")
        if payment.reversed_at is not None:
            raise ValidationAppError("Pagamento já estornado.")

        # `reverse_entry_for_module`, não `reverse_entry`: este lançamento
        # tem dono (este pagamento) — ver A19.
        await self._ledger.reverse_entry_for_module(user_id, payment.journal_entry_id)

        for allocation in payment.allocations:
            if allocation.target_type == PaymentTargetType.OBLIGATION:
                await self._obligations.revert_to_pending(user_id, allocation.target_id)
            elif allocation.target_type == PaymentTargetType.DEBT_INSTALLMENT:
                await self._debts.revert_installment_to_pending(user_id, allocation.target_id)
            elif allocation.target_type == PaymentTargetType.INVOICE:
                await self._cards.revert_invoice_payment(user_id, allocation.target_id, payment.id)

        payment.reversed_at = datetime.now(UTC)
        await self._db.flush()
        return payment
