import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules.planning.domain import (
    BudgetStatus,
    Contribution,
    classify_budget,
    first_day_of_month,
    next_month,
    project_completion_date,
)
from app.modules.planning.models import Budget, Goal, GoalContribution
from app.modules.planning.repository import BudgetRepository, GoalContributionRepository, GoalRepository
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.service import TransactionService


@dataclass(frozen=True)
class CategoryBudget:
    budget: Budget
    category_name: str
    spent: Decimal
    status: BudgetStatus


@dataclass(frozen=True)
class MonthSummary:
    month: date
    budgeted_total: Decimal
    spent_total: Decimal
    categories: list[CategoryBudget]
    uncategorized_spent: Decimal


@dataclass(frozen=True)
class GoalProgress:
    goal: Goal
    projected_completion: date | None


class PlanningService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._budgets = BudgetRepository(session)
        self._goals = GoalRepository(session)
        self._contributions = GoalContributionRepository(session)
        self._transactions = TransactionService(session)

    async def set_budget(
        self, user_id: uuid.UUID, category_id: uuid.UUID, month: date, budgeted_amount: Decimal
    ) -> Budget:
        if budgeted_amount <= 0:
            raise ValidationAppError("O valor orçado deve ser positivo.")

        await self._transactions.get_category(user_id, category_id)
        month_start = first_day_of_month(month)

        budget = await self._budgets.get_by_category_and_month(user_id, category_id, month_start)
        if budget is None:
            budget = Budget(
                user_id=user_id, category_id=category_id, month=month_start, budgeted_amount=budgeted_amount
            )
            self._budgets.add(budget)
        else:
            budget.budgeted_amount = budgeted_amount

        await self._db.flush()
        return budget

    async def delete_budget(self, user_id: uuid.UUID, budget_id: uuid.UUID) -> None:
        budget = await self._budgets.get_by_id(budget_id)
        if budget is None:
            raise NotFoundError("Orçamento não encontrado.")
        if budget.user_id != user_id:
            raise ForbiddenError("Orçamento não pertence ao usuário.")
        await self._budgets.delete(budget)
        await self._db.flush()

    async def get_month_summary(self, user_id: uuid.UUID, month: date) -> MonthSummary:
        month_start = first_day_of_month(month)
        month_end = next_month(month_start)

        budgets = await self._budgets.list_for_month(user_id, month_start)
        # A16: duas consultas em lote (categorias + gasto por categoria) em
        # vez de duas consultas POR orçamento do mês.
        categories_by_id = {
            category.id: category
            for category in await self._transactions.list_categories_by_ids(
                [budget.category_id for budget in budgets]
            )
        }
        spent_by_category = await self._transactions.monthly_amounts_by_category(
            user_id, TransactionKind.EXPENSE, month_start, month_end
        )
        # BL-06: a chave None agrupa gasto sem categoria (compra de
        # cartão/obrigação sem categoria escolhida, ou transação deixada
        # sem categoria) — ver JournalRepository.sum_signed_amount_by_category.
        uncategorized_spent = spent_by_category.get(None, Decimal("0"))
        categories: list[CategoryBudget] = []
        budgeted_total = Decimal("0")
        spent_total = Decimal("0")

        for budget in budgets:
            category = categories_by_id[budget.category_id]
            spent = spent_by_category.get(budget.category_id, Decimal("0"))
            categories.append(
                CategoryBudget(
                    budget=budget,
                    category_name=category.name,
                    spent=spent,
                    status=classify_budget(spent, budget.budgeted_amount),
                )
            )
            budgeted_total += budget.budgeted_amount
            spent_total += spent

        return MonthSummary(
            month=month_start,
            budgeted_total=budgeted_total,
            spent_total=spent_total,
            categories=categories,
            uncategorized_spent=uncategorized_spent,
        )

    async def create_goal(
        self, user_id: uuid.UUID, name: str, target_amount: Decimal, target_date: date | None = None
    ) -> Goal:
        if target_amount <= 0:
            raise ValidationAppError("O valor alvo deve ser positivo.")

        goal = Goal(user_id=user_id, name=name, target_amount=target_amount, target_date=target_date)
        self._goals.add(goal)
        await self._db.flush()
        return goal

    async def get_goal(self, user_id: uuid.UUID, goal_id: uuid.UUID) -> Goal:
        goal = await self._goals.get_by_id(goal_id)
        if goal is None:
            raise NotFoundError("Meta não encontrada.")
        if goal.user_id != user_id:
            raise ForbiddenError("Meta não pertence ao usuário.")
        return goal

    async def delete_goal(self, user_id: uuid.UUID, goal_id: uuid.UUID) -> None:
        goal = await self.get_goal(user_id, goal_id)
        await self._contributions.delete_for_goal(goal.id)
        # Sem relação ORM entre Goal e GoalContribution (só a FK crua), o
        # SQLAlchemy não sabe que os aportes precisam sumir ANTES da meta —
        # sem este flush em separado, as duas exclusões podem ser
        # despachadas na ordem errada e violar a FK.
        await self._db.flush()
        await self._goals.delete(goal)
        await self._db.flush()

    async def undo_last_contribution(self, user_id: uuid.UUID, goal_id: uuid.UUID) -> Goal:
        """U14: "aporte desfeito" — remove o aporte mais recente e devolve
        o valor para `current_amount`. Trava a meta (mesmo padrão de
        `add_contribution`) para uma corrida com um aporte novo não deixar
        `current_amount` inconsistente com a soma real dos aportes que
        sobraram."""
        goal = await self._goals.get_by_id_for_update(goal_id)
        if goal is None:
            raise NotFoundError("Meta não encontrada.")
        if goal.user_id != user_id:
            raise ForbiddenError("Meta não pertence ao usuário.")
        latest = await self._contributions.get_latest_for_goal(goal_id)
        if latest is None:
            raise ValidationAppError("Esta meta não tem nenhum aporte para desfazer.")
        await self._contributions.delete(latest)
        goal.current_amount -= latest.amount
        await self._db.flush()
        return goal

    async def add_contribution(
        self, user_id: uuid.UUID, goal_id: uuid.UUID, amount: Decimal, contributed_on: date
    ) -> Goal:
        if amount <= 0:
            raise ValidationAppError("O valor do aporte deve ser positivo.")

        # A2: trava a meta antes de somar `current_amount` — sem isto, N
        # aportes concorrentes liam o mesmo valor antes de qualquer um
        # gravar, e só o último UPDATE "vencia" (os outros eram perdidos
        # silenciosamente, apesar de cada requisição responder 200).
        goal = await self._goals.get_by_id_for_update(goal_id)
        if goal is None:
            raise NotFoundError("Meta não encontrada.")
        if goal.user_id != user_id:
            raise ForbiddenError("Meta não pertence ao usuário.")
        self._contributions.add(
            GoalContribution(goal_id=goal.id, amount=amount, contributed_on=contributed_on)
        )
        goal.current_amount += amount
        await self._db.flush()
        return goal

    async def list_goals(self, user_id: uuid.UUID, today: date) -> list[GoalProgress]:
        goals = await self._goals.list_for_user(user_id)
        contributions_by_goal = await self._contributions.list_for_goals([goal.id for goal in goals])
        progress: list[GoalProgress] = []
        for goal in goals:
            contributions = [
                Contribution(c.amount, c.contributed_on) for c in contributions_by_goal.get(goal.id, [])
            ]
            projected = project_completion_date(goal.current_amount, goal.target_amount, contributions, today)
            progress.append(GoalProgress(goal=goal, projected_completion=projected))
        return progress
