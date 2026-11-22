from dataclasses import dataclass

from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.shared.write_run_metadata.model.run_metadata import StepRun
from translate_pdf.translate.model.metadata import TranslationMetadata


@dataclass(frozen=True)
class PipelineResult:
    run_id: int | None
    success: bool
    duration_seconds: float
    ocr: Ocr2PdfMetadata | None
    translation: TranslationMetadata | None
    pdf: bytes | None
    steps: list[StepRun]
    errors: list[str]
