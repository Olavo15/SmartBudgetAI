import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.debts.domain import InstallmentStatus
from app.modules.debts.models import Debt, DebtInstallment


class DebtRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, debt: Debt) -> None:
        self._session.add(debt)

    async def get_by_id(self, debt_id: uuid.UUID) -> Debt | None:
        result = await self._session.execute(select(Debt).where(Debt.id == debt_id))
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, debt_id: uuid.UUID) -> Debt | None:
        """A2: trava a linha — usado por DebtService.cancel, que decide se
        a dívida pode ser cancelada."""
        result = await self._session.execute(
            select(Debt).where(Debt.id == debt_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Debt]:
        result = await self._session.execute(
            select(Debt).where(Debt.user_id == user_id).order_by(Debt.created_at)
        )
        return list(result.scalars().all())


class DebtInstallmentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, installment: DebtInstallment) -> None:
        self._session.add(installment)

    async def get_by_id(self, installment_id: uuid.UUID) -> DebtInstallment | None:
        result = await self._session.execute(
            select(DebtInstallment).where(DebtInstallment.id == installment_id)
        )
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, installment_id: uuid.UUID) -> DebtInstallment | None:
        """A2: trava a linha — ver ObligationRepository.get_by_id_for_update
        para o mesmo raciocínio aplicado a parcelas de dívida."""
        result = await self._session.execute(
            select(DebtInstallment).where(DebtInstallment.id == installment_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_for_debt(self, debt_id: uuid.UUID) -> list[DebtInstallment]:
        result = await self._session.execute(
            select(DebtInstallment)
            .where(DebtInstallment.debt_id == debt_id)
            .order_by(DebtInstallment.installment_number)
        )
        return list(result.scalars().all())

    async def list_pending_for_user(
        self, user_id: uuid.UUID, horizon: date
    ) -> list[tuple[DebtInstallment, str]]:
        """Parcelas pendentes com vencimento até `horizon`, de todas as
        dívidas do usuário, numa única query (em vez de uma por dívida)."""
        result = await self._session.execute(
            select(DebtInstallment, Debt.name)
            .join(Debt, DebtInstallment.debt_id == Debt.id)
            .where(
                Debt.user_id == user_id,
                DebtInstallment.status == InstallmentStatus.PENDING,
                DebtInstallment.due_date <= horizon,
            )
        )
        return [(installment, name) for installment, name in result.all()]
