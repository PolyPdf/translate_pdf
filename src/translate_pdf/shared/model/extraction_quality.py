from enum import StrEnum


class ExtractionQuality(StrEnum):
    UNKNOWN = "UNKNOWN"
    PASSED = "PASSED"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    FAILED = "FAILED"
