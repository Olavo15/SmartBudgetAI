import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.obligations.models import Obligation, RecurringRule


class RecurringRuleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, rule: RecurringRule) -> None:
        self._session.add(rule)

    async def get_by_id(self, rule_id: uuid.UUID) -> RecurringRule | None:
        result = await self._session.execute(select(RecurringRule).where(RecurringRule.id == rule_id))
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, rule_id: uuid.UUID) -> RecurringRule | None:
        """A2: trava a linha — usado por ObligationService.end_rule, que
        decide até quando a regra ainda gera ocorrências."""
        result = await self._session.execute(
            select(RecurringRule).where(RecurringRule.id == rule_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[RecurringRule]:
        result = await self._session.execute(select(RecurringRule).where(RecurringRule.user_id == user_id))
        return list(result.scalars().all())


class ObligationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, obligation: Obligation) -> None:
        self._session.add(obligation)

    async def get_by_id(self, obligation_id: uuid.UUID) -> Obligation | None:
        result = await self._session.execute(select(Obligation).where(Obligation.id == obligation_id))
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, obligation_id: uuid.UUID) -> Obligation | None:
        """A2: trava a linha até o fim da transação — sem isto, dois
        pagamentos concorrentes da MESMA obrigação liam `status=PENDING` ao
        mesmo tempo (antes de qualquer um gravar `PAID`) e os dois eram
        aceitos, debitando o dobro. Com `FOR UPDATE`, o segundo bloqueia até
        o primeiro confirmar — e então já lê `PAID` de verdade."""
        result = await self._session.execute(
            select(Obligation).where(Obligation.id == obligation_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Obligation]:
        result = await self._session.execute(
            select(Obligation).where(Obligation.user_id == user_id).order_by(Obligation.due_date)
        )
        return list(result.scalars().all())

    async def existing_due_dates_for_rule(self, rule_id: uuid.UUID) -> set[date]:
        result = await self._session.execute(
            select(Obligation.due_date).where(Obligation.recurring_rule_id == rule_id)
        )
        return set(result.scalars().all())

    async def list_for_rule(self, rule_id: uuid.UUID) -> list[Obligation]:
        result = await self._session.execute(
            select(Obligation).where(Obligation.recurring_rule_id == rule_id).order_by(Obligation.due_date)
        )
        return list(result.scalars().all())
