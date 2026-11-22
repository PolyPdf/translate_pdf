from dataclasses import dataclass

from .judgment import Judgment
from .word_score import WordScore


@dataclass(frozen=True)
class PageResult:
    page: int
    ocr: WordScore
    translation: WordScore
    pdf: WordScore | None
    missing_terms: tuple[str, ...]
    judgment: Judgment | None
    pdf_judgment: Judgment | None
