from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from translate_pdf.shared.language.model.language import Language

from .reference_page import ReferencePage

type SampleStyle = Literal[
    "text",
    "scanned",
    "scientific",
    "scientific-line",
    "scientific-bar",
    "manga",
    "manhwa",
    "vertical",
]


@dataclass(frozen=True)
class BenchmarkCase:
    name: str
    pdf: Path
    source_language: Language
    pages: tuple[ReferencePage, ...]
    synonyms: tuple[tuple[str, ...], ...] = ()
    style: SampleStyle = "text"
    artwork_sha256: str | None = None
