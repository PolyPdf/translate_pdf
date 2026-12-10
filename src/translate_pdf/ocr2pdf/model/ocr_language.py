"""OCR language choices exposed by the SDK."""

from enum import StrEnum


class OCRLanguage(StrEnum):
    """Supported OCR languages identified by ISO 639-3 codes."""

    ENGLISH = "eng"
    JAPANESE = "jpn"
    SPANISH = "spa"
