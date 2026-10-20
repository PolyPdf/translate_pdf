from dataclasses import dataclass

from .ocr_result import OcrResult


@dataclass(frozen=True)
class TimedPageResult:
    result: OcrResult
    duration_seconds: float


@dataclass(frozen=True)
class PageBatchResult:
    pages: list[TimedPageResult]
    error: Exception | None = None
