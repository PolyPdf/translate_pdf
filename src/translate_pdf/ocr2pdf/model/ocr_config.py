"""Typed OCR settings accepted by the SDK and standalone adapter."""

from dataclasses import dataclass, field

from ...shared.language.model.language import Language
from .constant import DEFAULT_OCR_WORKERS
from .llm_ocr_config import LlmOcrConfig
from .ocr_dpi import OCRDpi


@dataclass(frozen=True)
class OCRConfig:
    """OCR behavior and processing limits supplied to the SDK.

    Attributes:
        ocr_language: Expected language of text on source pages.
        ocr_dpi: Rasterization resolution used by OCR providers.
        max_workers: Maximum concurrent OCR workers in the host process.
        llm_ocr: Vision model settings for the LLM OCR provider.
        minimum_extracted_text_length: Minimum native text before OCR is chosen.
        minimum_drawing_count_for_ocr: Drawing threshold that forces OCR.
        minimum_image_coverage_for_ocr: Image area fraction that forces OCR.
    """

    ocr_language: Language = Language.JAPANESE
    ocr_dpi: OCRDpi = OCRDpi.MEDIUM
    max_workers: int = DEFAULT_OCR_WORKERS
    llm_ocr: LlmOcrConfig = field(default_factory=LlmOcrConfig)

    # A mostly raster page with less native text than this is a candidate for OCR.
    # This does not apply to pages whose drawings indicate outlined visual text.
    minimum_extracted_text_length: int = 3
    # OCR is forced when the page contains at least this many drawings.
    minimum_drawing_count_for_ocr: int = 100
    # OCR is forced when an image covers at least this page fraction.
    minimum_image_coverage_for_ocr: float = 0.5

    def __post_init__(self) -> None:
        """Validate OCR provider settings and processing thresholds."""
        if not isinstance(self.ocr_language, Language):
            raise TypeError("ocr_language must be a Language member")
        if not isinstance(self.ocr_dpi, OCRDpi):
            raise TypeError("ocr_dpi must be an OCRDpi member")
        if not isinstance(self.llm_ocr, LlmOcrConfig):
            raise TypeError("llm_ocr must be an LlmOcrConfig instance")
        if isinstance(self.max_workers, bool) or not isinstance(self.max_workers, int):
            raise TypeError("max_workers must be an integer")
        if self.max_workers < 1:
            raise ValueError("max_workers must be at least 1")
        if (
            isinstance(self.minimum_extracted_text_length, bool)
            or not isinstance(self.minimum_extracted_text_length, int)
            or self.minimum_extracted_text_length < 0
        ):
            raise ValueError("minimum_extracted_text_length must be non-negative")
        if (
            isinstance(self.minimum_drawing_count_for_ocr, bool)
            or not isinstance(self.minimum_drawing_count_for_ocr, int)
            or self.minimum_drawing_count_for_ocr < 0
        ):
            raise ValueError("minimum_drawing_count_for_ocr must be non-negative")
        if (
            isinstance(self.minimum_image_coverage_for_ocr, bool)
            or not isinstance(self.minimum_image_coverage_for_ocr, (int, float))
            or not 0 <= self.minimum_image_coverage_for_ocr <= 1
        ):
            raise ValueError("minimum_image_coverage_for_ocr must be between 0 and 1")
