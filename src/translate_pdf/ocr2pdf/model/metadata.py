from typing import Literal, Protocol, TypedDict

import pymupdf


class BoundingBox(TypedDict):
    x: float
    y: float
    width: float
    height: float


class TextMetadata(TypedDict):
    text: str
    fontFamily: str | None
    fontSize: str
    boundingBox: BoundingBox


class PageMetadata(TypedDict):
    page: int
    text: list[TextMetadata]


class StepMetadata(TypedDict):
    success: bool
    neededOcr: bool
    status: str
    errorList: list[str]
    artifacts: list[str]
    data: list[PageMetadata]


class TextSpan(TypedDict):
    text: str
    font: str
    size: float
    bbox: tuple[float, float, float, float]


class TextLine(TypedDict):
    spans: list[TextSpan]


class TextBlock(TypedDict, total=False):
    lines: list[TextLine]


class TextPageData(TypedDict):
    blocks: list[TextBlock]


class TextPage(Protocol):
    def get_text(
        self,
        format: Literal["dict"],
        *,
        textpage: pymupdf.TextPage | None = None,
    ) -> TextPageData:
        ...
