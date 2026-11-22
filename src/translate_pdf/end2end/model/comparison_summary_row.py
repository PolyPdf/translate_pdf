from dataclasses import dataclass


@dataclass(frozen=True)
class ComparisonSummaryRow:
    case_name: str
    iteration: int
    ocr_score: float | None
    quality_score: float | None
    pdf_score: float | None
    confidence: float | None
    seconds: float | None
    tokens: int | None
    passed: bool
    has_pdf: bool
