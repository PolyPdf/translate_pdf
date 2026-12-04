import hashlib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pymupdf
from PIL import ImageFont


@dataclass(frozen=True)
class FontAsset:
    family: str
    style: str
    path: Path
    metrics: ImageFont.FreeTypeFont

    @cached_property
    def pdf_font(self) -> pymupdf.Font:
        return pymupdf.Font(fontfile=self.path.as_posix())

    @cached_property
    def sha256(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()
