from dataclasses import dataclass

from ...ocr2pdf.model.metadata import TextMetadata
from ...translate.model.metadata import TranslatedTextMetadata


@dataclass(frozen=True)
class LineSpan:
    source: TextMetadata
    translated: TranslatedTextMetadata
