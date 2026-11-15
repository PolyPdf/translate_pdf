from dataclasses import dataclass
from typing import TypedDict

from ...shared.litellm.model.token_usage import TokenUsage


@dataclass(frozen=True)
class BoundingBox:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class TextMetadata:
    text: str
    font_family: str | None
    font_size: str
    bounding_box: BoundingBox


@dataclass(frozen=True)
class PageMetadata:
    page: int
    text: list[TextMetadata]


@dataclass(frozen=True)
class Ocr2PdfMetadata:
    run_id: int
    document_id: int
    ocr_provider: str
    duration_seconds: float
    success: bool
    needed_ocr: bool
    status: str
    error_list: list[str]
    artifacts: list[str]
    token_usage: TokenUsage
    data: list[PageMetadata]


class TextSpan(TypedDict):
    text: str
    font: str
    size: float
    bbox: tuple[float, float, float, float]
