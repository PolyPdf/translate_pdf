from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .extraction_quality import ExtractionQuality
from .page_extraction_method import PageExtractionMethod
from .processing_status import ProcessingStatus


@dataclass(frozen=True)
class DocumentPage:
    id: int
    document_id: int
    page_number: int
    page_content: str | None
    content_sha256: bytes | None
    image_sha256: bytes | None
    ocr_confidence: Decimal | None
    ocr_provider: str | None
    extraction_config_sha256: bytes | None
    extraction_method: PageExtractionMethod | None
    extraction_status: ProcessingStatus
    quality_status: ExtractionQuality
    quality_flags: list[str]
    attempts: int
    error_message: str | None
    started_at: datetime | None
    extracted_at: datetime | None
    created_at: datetime
    updated_at: datetime
