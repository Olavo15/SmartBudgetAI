import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.categorization.domain import (
    MIN_SAMPLES_FOR_SUGGESTION,
    IncrementalCategorizer,
    normalize_description,
)
from app.modules.categorization.models import CategorizationModel
from app.modules.categorization.repository import CategorizationModelRepository
from app.modules.transactions.service import TransactionService


@dataclass(frozen=True)
class CategorySuggestion:
    category_id: uuid.UUID
    category_name: str
    confidence: float


class CategorizationService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._models = CategorizationModelRepository(session)
        self._transactions = TransactionService(session)

    async def _load(self, user_id: uuid.UUID) -> tuple[CategorizationModel | None, IncrementalCategorizer]:
        row = await self._models.get_by_user(user_id)
        if row is None:
            return None, IncrementalCategorizer()
        return row, IncrementalCategorizer.from_state(row.state)

    async def learn(self, user_id: uuid.UUID, description: str, category_id: uuid.UUID) -> None:
        row, model = await self._load(user_id)
        model.learn_one(normalize_description(description), str(category_id))
        state = model.to_state()

        if row is None:
            row = CategorizationModel(user_id=user_id, state=state, sample_count=1)
            self._models.add(row)
        else:
            row.state = state
            row.sample_count += 1

        await self._db.flush()

    async def suggest(self, user_id: uuid.UUID, description: str) -> CategorySuggestion | None:
        row, model = await self._load(user_id)
        if row is None or row.sample_count < MIN_SAMPLES_FOR_SUGGESTION:
            return None

        probabilities = model.predict_proba_one(normalize_description(description))
        if not probabilities:
            return None

        category_id_str, confidence = max(probabilities.items(), key=lambda item: item[1])
        try:
            category_id = uuid.UUID(category_id_str)
        except ValueError:
            return None

        category = await self._transactions.get_category(user_id, category_id)
        return CategorySuggestion(category_id=category.id, category_name=category.name, confidence=confidence)
