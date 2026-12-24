import uuid

from pydantic import BaseModel, ConfigDict


class CategorySuggestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_id: uuid.UUID
    category_name: str
    confidence: float
