from dataclasses import dataclass

from ...model.extraction_quality import ExtractionQuality
from ...model.processing_status import ProcessingStatus


@dataclass(frozen=True)
class TranslationPageSource:
    id: int
    page_number: int
    extraction_status: ProcessingStatus
    quality_status: ExtractionQuality
