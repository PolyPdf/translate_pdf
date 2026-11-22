from dataclasses import dataclass


@dataclass(frozen=True)
class ComparisonEntry:
    case_name: str
    iteration: int
    source_pdf: bytes
    translated_pdf: bytes | None
    quality_score: float | None
    pdf_score: float | None
    passed: bool
    ocr_score: float | None = None
    confidence: float | None = None
    seconds: float | None = None
    tokens: int | None = None
