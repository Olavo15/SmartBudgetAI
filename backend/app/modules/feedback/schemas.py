import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.modules.feedback.domain import FeedbackRating


class FeedbackCreateRequest(BaseModel):
    subject_type: str
    subject_key: str
    rating: FeedbackRating
    comment: str | None = None


class FeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject_type: str
    subject_key: str
    rating: FeedbackRating
    comment: str | None
    created_at: datetime
