from dataclasses import dataclass
from typing import Literal

from ...ocr2pdf.model.metadata import BoundingBox


@dataclass(frozen=True)
class LayoutPlacement:
    span_ids: tuple[int, ...]
    bounding_box: BoundingBox
    erase_regions: tuple[BoundingBox, ...]
    font_index: int
    font_size: float
    text_color: str
    background_color: str
    alignment: Literal["left", "center", "right", "justify"]
    bold: bool
    italic: bool
    rotation: int
