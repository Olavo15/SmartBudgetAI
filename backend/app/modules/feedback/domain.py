from enum import Enum

from app.core.errors import ValidationAppError

MAX_SUBJECT_KEY_LENGTH = 300
MAX_COMMENT_LENGTH = 500


class FeedbackRating(str, Enum):
    HELPFUL = "helpful"
    NOT_HELPFUL = "not_helpful"


def validate_subject(subject_type: str, subject_key: str) -> tuple[str, str]:
    subject_type = subject_type.strip().lower()
    subject_key = subject_key.strip()
    if not subject_type:
        raise ValidationAppError("O tipo do insight é obrigatório.")
    if not subject_key:
        raise ValidationAppError("A identificação do insight é obrigatória.")
    if len(subject_key) > MAX_SUBJECT_KEY_LENGTH:
        raise ValidationAppError(f"A identificação do insight deve ter no máximo {MAX_SUBJECT_KEY_LENGTH} caracteres.")
    return subject_type, subject_key
