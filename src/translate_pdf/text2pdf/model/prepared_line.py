from dataclasses import dataclass

import pymupdf

from .resolved_font import ResolvedFont


@dataclass(frozen=True)
class PreparedLine:
    box: pymupdf.Rect
    text: str
    font: ResolvedFont
    font_size: float
