from dataclasses import dataclass

from .metadata import TextMetadata


@dataclass(frozen=True)
class OcrResult:
    page_number: int
    text: str
    metadata: list[TextMetadata]
    ocr_attempted: bool
    native_fallback: bool = False
