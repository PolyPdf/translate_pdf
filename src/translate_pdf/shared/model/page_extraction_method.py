from enum import StrEnum


class PageExtractionMethod(StrEnum):
    NATIVE = "NATIVE"
    OCR = "OCR"
    NATIVE_FALLBACK = "NATIVE_FALLBACK"
    CACHED = "CACHED"
