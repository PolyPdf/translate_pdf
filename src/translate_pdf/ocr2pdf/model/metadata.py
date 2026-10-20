from typing import TypedDict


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
    ocr_provider: str
    durationSeconds: float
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
