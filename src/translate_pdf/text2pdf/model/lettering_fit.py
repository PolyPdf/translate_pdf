from dataclasses import dataclass
from typing import Literal

from .layout_placement import LayoutPlacement
from .text2pdf_config import Text2PdfConfig


@dataclass(frozen=True)
class LetteringFit:
    placement: LayoutPlacement
    config: Text2PdfConfig
    minimum_scale: float
    mode: Literal[
        "planned", "reduced_padding_and_size", "ocr_bounds", "enclosure", "compact"
    ]
    actual_font_size: float | None = None
