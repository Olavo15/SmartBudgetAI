import uuid

from sqlalchemy import ForeignKey, Integer, JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CategorizationModel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "categorization_models"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, unique=True, index=True
    )
    # A19: JSON, não mais bytes de `pickle.dumps` — ver
    # app.modules.categorization.domain.IncrementalCategorizer.
    state: Mapped[dict] = mapped_column(JSON, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
