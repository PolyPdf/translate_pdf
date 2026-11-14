from dataclasses import dataclass

import pymupdf
from PIL import ImageFont


@dataclass(frozen=True)
class ResolvedFont:
    resource_name: str
    metrics: pymupdf.Font
    pillow_metrics: ImageFont.FreeTypeFont | None = None
