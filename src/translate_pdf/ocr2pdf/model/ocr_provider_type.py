from enum import StrEnum


class OcrProviderType(StrEnum):
    PYMUPDF = "pymupdf"
    PYMUPDF4LLM = "pymupdf4llm"
    RAPIDOCR = "rapidocr"
    RAPIDTESS = "rapidtess"
