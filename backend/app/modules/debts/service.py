import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import add_months
from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.core.money import split_amount
from app.modules.accounts.domain import normal_balance_sign
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.debts.domain import DebtStatus, InstallmentStatus
from app.modules.debts.models import Debt, DebtInstallment
from app.modules.debts.repository import DebtInstallmentRepository, DebtRepository


class DebtService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._debts = DebtRepository(session)
        self._installments = DebtInstallmentRepository(session)
        self._ledger = LedgerService(session)

    async def create_debt(
        self,
        user_id: uuid.UUID,
        name: str,
        principal_amount: Decimal,
        number_of_installments: int,
        first_due_date: date,
        cash_account_id: uuid.UUID | None,
        liability_account_id: uuid.UUID,
        total_interest: Decimal = Decimal("0"),
        interest_rate: Decimal | None = None,
        interest_expense_account_id: uuid.UUID | None = None,
        currency: str = "BRL",
        contracted_on: date | None = None,
        is_pre_existing: bool = False,
    ) -> Debt:
        """A15: `contracted_on` é quando o dinheiro de verdade entrou (ou,
        numa dívida já existente, quando ela começou) — por padrão igual a
        `first_due_date` só para não quebrar quem não passa o argumento,
        mas uma dívida contratada hoje com a 1ª parcela só daqui 30 dias
        NÃO deveria lançar o principal como recebido daqui 30 dias (ver
        diagnóstico abaixo).

        `is_pre_existing=True` é "já tinha essa dívida antes de usar o
        app": não há caixa novo entrando, então o principal é lançado
        contra o patrimônio inicial (mesmo raciocínio de "Quanto você tem
        hoje?" em LedgerService.create_account), não contra `cash_account_id`
        (que fica opcional nesse caso)."""
        if number_of_installments <= 0:
            raise ValidationAppError("Número de parcelas deve ser positivo.")
        if total_interest > 0 and interest_expense_account_id is None:
            raise ValidationAppError("Dívida com juros exige uma conta de despesa de juros.")
        if not is_pre_existing and cash_account_id is None:
            raise ValidationAppError("Informe a conta que recebeu o dinheiro do empréstimo.")

        # A1: cash_account_id/liability_account_id já são validados abaixo
        # por post_entry (que checa posse de cada conta via
        # LedgerService.get_account) — mas interest_expense_account_id só
        # seria usado muito depois, na primeira parcela paga com juros (ver
        # PaymentService._resolve_target_lines). Sem checar aqui, um usuário
        # A conseguia criar uma dívida com juros apontando a despesa de
        # juros para uma conta de B (201 aceito).
        if interest_expense_account_id is not None:
            await self._ledger.get_account(user_id, interest_expense_account_id)

        effective_date = contracted_on or first_due_date
        if is_pre_existing:
            # Sem caixa novo: o principal só declara um passivo que já
            # existia, com contrapartida no patrimônio inicial — do
            # contrário, o patrimônio líquido de HOJE cairia pelo valor
            # cheio da dívida (A15), mesmo que ela já estivesse sendo paga
            # há meses antes de entrar no sistema.
            liability_account = await self._ledger.get_account(user_id, liability_account_id)
            equity_account = await self._ledger.get_or_create_opening_balance_account(user_id, currency)
            sign = normal_balance_sign(liability_account.type)
            contracting_entry = await self._ledger.post_entry(
                user_id,
                f"Dívida já existente: {name}",
                effective_date,
                lines=[
                    PostedLine(liability_account_id, sign * principal_amount, currency),
                    PostedLine(equity_account.id, -sign * principal_amount, currency),
                ],
            )
        else:
            # Principal de empréstimo NOVO não é receita: debita caixa (na
            # data em que o dinheiro de verdade entrou), credita o passivo.
            contracting_entry = await self._ledger.post_entry(
                user_id,
                f"Contratação: {name}",
                effective_date,
                lines=[
                    PostedLine(cash_account_id, principal_amount, currency),
                    PostedLine(liability_account_id, -principal_amount, currency),
                ],
            )

        debt = Debt(
            user_id=user_id,
            liability_account_id=liability_account_id,
            name=name,
            principal_amount=principal_amount,
            interest_rate=interest_rate,
            interest_expense_account_id=interest_expense_account_id,
            journal_entry_id=contracting_entry.id,
        )
        self._debts.add(debt)
        await self._db.flush()

        principal_parts = split_amount(principal_amount, number_of_installments)
        interest_parts = (
            split_amount(total_interest, number_of_installments)
            if total_interest
            else [Decimal("0")] * number_of_installments
        )

        for index in range(number_of_installments):
            installment = DebtInstallment(
                debt_id=debt.id,
                installment_number=index + 1,
                due_date=add_months(first_due_date, index),
                principal_component=principal_parts[index],
                interest_component=interest_parts[index],
            )
            self._installments.add(installment)

        await self._db.flush()
        return debt

    async def get_debt(self, user_id: uuid.UUID, debt_id: uuid.UUID) -> Debt:
        debt = await self._debts.get_by_id(debt_id)
        if debt is None:
            raise NotFoundError("Dívida não encontrada.")
        if debt.user_id != user_id:
            raise ForbiddenError("Dívida não pertence ao usuário.")
        return debt

    async def list_debts(self, user_id: uuid.UUID) -> list[Debt]:
        return await self._debts.list_for_user(user_id)

    async def list_installments(self, user_id: uuid.UUID, debt_id: uuid.UUID) -> list[DebtInstallment]:
        await self.get_debt(user_id, debt_id)
        return await self._installments.list_for_debt(debt_id)

    async def list_pending_installments_due_by(
        self, user_id: uuid.UUID, horizon: date
    ) -> list[tuple[DebtInstallment, str]]:
        return await self._installments.list_pending_for_user(user_id, horizon)

    async def get_installment(self, user_id: uuid.UUID, installment_id: uuid.UUID) -> DebtInstallment:
        installment = await self._installments.get_by_id(installment_id)
        if installment is None:
            raise NotFoundError("Parcela não encontrada.")
        await self.get_debt(user_id, installment.debt_id)
        return installment

    async def get_installment_for_update(self, user_id: uuid.UUID, installment_id: uuid.UUID) -> DebtInstallment:
        """Mesma checagem de `get_installment`, mas travando a linha (A2) —
        usado no caminho que decide se a parcela pode ser paga."""
        installment = await self._installments.get_by_id_for_update(installment_id)
        if installment is None:
            raise NotFoundError("Parcela não encontrada.")
        await self.get_debt(user_id, installment.debt_id)
        return installment

    async def mark_installment_paid(self, user_id: uuid.UUID, installment_id: uuid.UUID) -> DebtInstallment:
        """Chamado pelo módulo Payments após a liquidação; não exposto como rota própria."""
        installment = await self.get_installment(user_id, installment_id)
        if installment.status == InstallmentStatus.PAID:
            raise ValidationAppError("Parcela já paga.")
        installment.status = InstallmentStatus.PAID
        await self._db.flush()

        debt = await self._debts.get_by_id(installment.debt_id)
        all_installments = await self._installments.list_for_debt(debt.id)
        if all(i.status == InstallmentStatus.PAID for i in all_installments):
            debt.status = DebtStatus.SETTLED

        return installment

    async def revert_installment_to_pending(self, user_id: uuid.UUID, installment_id: uuid.UUID) -> DebtInstallment:
        """Chamado por PaymentService.reverse_payment ao desfazer um
        pagamento. Não exposto como rota própria."""
        installment = await self.get_installment_for_update(user_id, installment_id)
        if installment.status != InstallmentStatus.PAID:
            raise ValidationAppError("Só é possível reverter uma parcela paga.")
        installment.status = InstallmentStatus.PENDING
        await self._db.flush()

        debt = await self._debts.get_by_id(installment.debt_id)
        if debt is not None and debt.status == DebtStatus.SETTLED:
            debt.status = DebtStatus.ACTIVE
        return installment

    async def get_debt_for_update(self, user_id: uuid.UUID, debt_id: uuid.UUID) -> Debt:
        """Mesma checagem de `get_debt`, mas travando a linha (A2) — usado
        por `cancel`, que decide se a dívida pode ser cancelada."""
        debt = await self._debts.get_by_id_for_update(debt_id)
        if debt is None:
            raise NotFoundError("Dívida não encontrada.")
        if debt.user_id != user_id:
            raise ForbiddenError("Dívida não pertence ao usuário.")
        return debt

    async def cancel(self, user_id: uuid.UUID, debt_id: uuid.UUID) -> Debt:
        """BL-04: antes, uma dívida cadastrada com erro não tinha conserto —
        só cancela se nenhuma parcela já foi paga, e estorna o principal
        reconhecido na contratação (ver create_debt)."""
        debt = await self.get_debt_for_update(user_id, debt_id)
        if debt.status == DebtStatus.CANCELED:
            raise ValidationAppError("Dívida já cancelada.")
        installments = await self._installments.list_for_debt(debt.id)
        if any(i.status == InstallmentStatus.PAID for i in installments):
            raise ValidationAppError("Não é possível cancelar uma dívida com parcelas já pagas.")
        if debt.journal_entry_id is None:
            raise ValidationAppError(
                "Esta dívida foi criada antes do estorno de contratação existir e não pode ser cancelada."
            )

        await self._ledger.reverse_entry_for_module(user_id, debt.journal_entry_id)
        for installment in installments:
            if installment.status == InstallmentStatus.PENDING:
                installment.status = InstallmentStatus.CANCELED
        debt.status = DebtStatus.CANCELED
        await self._db.flush()
        return debt
