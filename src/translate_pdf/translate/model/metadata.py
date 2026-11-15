from dataclasses import dataclass

from ...ocr2pdf.model.metadata import BoundingBox
from ...shared.litellm.model.token_usage import TokenUsage


@dataclass(frozen=True)
class TextTranslationMetadata:
    source_text: str
    translation: str
    warning: str | None = None


@dataclass(frozen=True)
class TranslatedTextMetadata:
    translation: TextTranslationMetadata
    font_family: str | None
    font_size: str
    bounding_box: BoundingBox


@dataclass(frozen=True)
class TranslatedPageMetadata:
    page: int
    text: list[TranslatedTextMetadata]


@dataclass(frozen=True)
class TranslationMetadata:
    model: str
    source_language: str
    target_language: str
    duration_seconds: float
    success: bool
    status: str
    error_list: list[str]
    artifacts: list[str]
    token_usage: TokenUsage
    cached_pages: int
    translated_pages: int
    data: list[TranslatedPageMetadata]
