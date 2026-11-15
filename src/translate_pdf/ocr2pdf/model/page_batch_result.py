from dataclasses import dataclass

from ...shared.litellm.model.token_usage import TokenUsage
from .ocr_result import OcrResult


@dataclass(frozen=True)
class TimedPageResult:
    result: OcrResult
    duration_seconds: float


@dataclass(frozen=True)
class PageBatchResult:
    pages: list[TimedPageResult]
    token_usage: TokenUsage
    error: Exception | None = None
