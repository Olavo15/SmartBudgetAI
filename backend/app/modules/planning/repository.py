import uuid
from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.planning.models import Budget, Goal, GoalContribution


class BudgetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, budget: Budget) -> None:
        self._session.add(budget)

    async def get_by_id(self, budget_id: uuid.UUID) -> Budget | None:
        result = await self._session.execute(select(Budget).where(Budget.id == budget_id))
        return result.scalar_one_or_none()

    async def delete(self, budget: Budget) -> None:
        await self._session.delete(budget)

    async def get_by_category_and_month(
        self, user_id: uuid.UUID, category_id: uuid.UUID, month: date
    ) -> Budget | None:
        result = await self._session.execute(
            select(Budget).where(
                Budget.user_id == user_id, Budget.category_id == category_id, Budget.month == month
            )
        )
        return result.scalar_one_or_none()

    async def list_for_month(self, user_id: uuid.UUID, month: date) -> list[Budget]:
        result = await self._session.execute(
            select(Budget).where(Budget.user_id == user_id, Budget.month == month)
        )
        return list(result.scalars().all())


class GoalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, goal: Goal) -> None:
        self._session.add(goal)

    async def delete(self, goal: Goal) -> None:
        await self._session.delete(goal)

    async def get_by_id(self, goal_id: uuid.UUID) -> Goal | None:
        result = await self._session.execute(select(Goal).where(Goal.id == goal_id))
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, goal_id: uuid.UUID) -> Goal | None:
        """A2: trava a linha — sem isto, N aportes concorrentes liam o
        mesmo `current_amount` antes de qualquer um somar e gravar, e só o
        último `UPDATE` "vencia" (os outros se perdiam, apesar de cada
        requisição ter respondido 200)."""
        result = await self._session.execute(select(Goal).where(Goal.id == goal_id).with_for_update())
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Goal]:
        result = await self._session.execute(
            select(Goal).where(Goal.user_id == user_id).order_by(Goal.created_at)
        )
        return list(result.scalars().all())


class GoalContributionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, contribution: GoalContribution) -> None:
        self._session.add(contribution)

    async def delete(self, contribution: GoalContribution) -> None:
        await self._session.delete(contribution)

    async def get_latest_for_goal(self, goal_id: uuid.UUID) -> GoalContribution | None:
        result = await self._session.execute(
            select(GoalContribution)
            .where(GoalContribution.goal_id == goal_id)
            .order_by(GoalContribution.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def delete_for_goal(self, goal_id: uuid.UUID) -> None:
        """Usado só ao excluir a meta inteira (ver PlanningService.
        delete_goal) — sem `ON DELETE CASCADE` na FK, apagar a meta com
        aportes já registrados quebraria com um erro de integridade cru."""
        contributions = await self.list_for_goal(goal_id)
        for contribution in contributions:
            await self._session.delete(contribution)

    async def list_for_goal(self, goal_id: uuid.UUID) -> list[GoalContribution]:
        result = await self._session.execute(
            select(GoalContribution)
            .where(GoalContribution.goal_id == goal_id)
            .order_by(GoalContribution.contributed_on)
        )
        return list(result.scalars().all())

    async def list_for_goals(self, goal_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[GoalContribution]]:
        """Contribuições de várias metas numa única query (em vez de uma
        consulta por meta) — ver PlanningService.list_goals."""
        if not goal_ids:
            return {}
        result = await self._session.execute(
            select(GoalContribution)
            .where(GoalContribution.goal_id.in_(goal_ids))
            .order_by(GoalContribution.goal_id, GoalContribution.contributed_on)
        )
        by_goal: dict[uuid.UUID, list[GoalContribution]] = defaultdict(list)
        for contribution in result.scalars().all():
            by_goal[contribution.goal_id].append(contribution)
        return dict(by_goal)
