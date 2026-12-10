"""OCR provider choices exposed to SDK consumers."""

from enum import StrEnum


class OcrProviderType(StrEnum):
    """Supported text extraction and OCR backends."""

    LLM_OCR = "llm_ocr"
    PYMUPDF = "pymupdf"
    PYMUPDF4LLM = "pymupdf4llm"
    RAPIDOCR = "rapidocr"
    RAPIDTESS = "rapidtess"
