from enum import StrEnum


class OcrProviderType(StrEnum):
    LLM_OCR = "llm_ocr"
    PYMUPDF = "pymupdf"
    PYMUPDF4LLM = "pymupdf4llm"
    RAPIDOCR = "rapidocr"
    RAPIDTESS = "rapidtess"
