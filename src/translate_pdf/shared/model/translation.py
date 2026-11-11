from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TypedDict

from .processing_status import ProcessingStatus


class TranslationSpan(TypedDict):
    index: int
    translation: str
    warning: str | None


@dataclass(frozen=True)
class Translation:
    id: int
    page_id: int
    language_id: int
    source_language: str
    source_sha256: bytes
    provider_sha256: bytes
    llm_model: str
    prompt_version: str
    translated_content: str | None
    span_translations: list[TranslationSpan]
    confidence: Decimal | None
    status: ProcessingStatus
    attempts: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
