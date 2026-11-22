from dataclasses import dataclass

from translate_pdf.shared.litellm.model.token_usage import TokenUsage
from translate_pdf.shared.write_run_metadata.model.run_metadata import StepRun

from .page_result import PageResult


@dataclass(frozen=True)
class AttemptResult:
    attempt_id: int
    case_name: str
    iteration: int
    run_id: int | None
    pipeline_success: bool
    passed: bool
    quality_score: float
    ocr_score: float
    word_score: float
    pdf_word_score: float | None
    pdf_score: float | None
    judge_confidence: float | None
    pipeline_seconds: float
    evaluation_seconds: float
    pipeline_tokens: TokenUsage
    judge_tokens: TokenUsage
    steps: list[StepRun]
    pages: list[PageResult]
    errors: list[str]
    output_pdf: str | None = None
