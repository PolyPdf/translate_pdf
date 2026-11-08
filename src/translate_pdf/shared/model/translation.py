from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .processing_status import ProcessingStatus


@dataclass(frozen=True)
class Translation:
    id: int
    page_id: int
    language_id: int
    source_sha256: bytes
    llm_model: str
    prompt_version: str
    translated_content: str | None
    confidence: Decimal | None
    status: ProcessingStatus
    attempts: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
