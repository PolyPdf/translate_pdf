from dataclasses import dataclass, field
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
    # Pages this run judged not good enough to translate. Kept with the run because
    # the shared page rows can be overwritten by concurrent runs.
    low_confidence_pages: list[int] = field(default_factory=list)


class TextSpan(TypedDict):
    text: str
    font: str
    size: float
    bbox: tuple[float, float, float, float]
