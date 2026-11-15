from dataclasses import dataclass

from ...ocr2pdf.model.metadata import BoundingBox


@dataclass(frozen=True)
class TextLine:
    source_text: str
    translated_text: str
    bounding_box: BoundingBox
    font_family: str | None
    font_size: float
    center_x: float
    center_y: float
