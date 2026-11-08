from dataclasses import dataclass

from ....ocr2pdf.model.metadata import PageMetadata
from ...model.page_extraction_method import PageExtractionMethod


@dataclass(frozen=True)
class CachedPage:
    page_content: str
    content_sha256: bytes
    extraction_method: PageExtractionMethod
    metadata: PageMetadata
