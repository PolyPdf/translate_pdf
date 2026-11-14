from dataclasses import dataclass
from pathlib import Path

from PIL import ImageFont


@dataclass(frozen=True)
class FontAsset:
    family: str
    style: str
    path: Path
    metrics: ImageFont.FreeTypeFont
