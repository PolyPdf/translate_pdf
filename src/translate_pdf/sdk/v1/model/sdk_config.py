"""Version 1 SDK processing settings."""

from dataclasses import dataclass, field

from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_provider_type import OcrProviderType
from translate_pdf.shared.config.model.constant import DEFAULT_TARGET_LANGUAGE
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.translate.model.translation_provider_config import (
    TranslationProviderConfig,
)
from translate_pdf.translate.model.translation_provider_type import (
    TranslationProviderType,
)


@dataclass(frozen=True)
class SdkConfig:
    """Typed processing settings supplied by the consuming application.

    Attributes:
        ocr_provider: Engine used to extract text and page layout.
        ocr: OCR language, quality, concurrency, and model settings.
        text2pdf: Rendering and optional visual model settings.
        translation_provider: Translation backend selection.
        translation: Translation model, endpoint, limits, and credential.
        source_language: Optional ISO 639-3 source language override.
        target_language: ISO 639-3 destination language.
        no_cache: Whether reusable OCR, translation, and PDF entries are bypassed.
    """

    ocr_provider: OcrProviderType = OcrProviderType.RAPIDOCR
    ocr: OCRConfig = field(default_factory=OCRConfig)
    text2pdf: Text2PdfConfig = field(default_factory=Text2PdfConfig)
    translation_provider: TranslationProviderType = TranslationProviderType.LITELLM
    translation: TranslationProviderConfig = field(
        default_factory=TranslationProviderConfig
    )
    source_language: str | None = None
    target_language: str = DEFAULT_TARGET_LANGUAGE
    no_cache: bool = False

    def __post_init__(self) -> None:
        """Validate settings and reject values with incompatible types."""
        if not isinstance(self.ocr_provider, OcrProviderType):
            raise TypeError("ocr_provider must be an OcrProviderType")
        if not isinstance(self.ocr, OCRConfig):
            raise TypeError("ocr must be an OCRConfig")
        if not isinstance(self.text2pdf, Text2PdfConfig):
            raise TypeError("text2pdf must be a Text2PdfConfig")
        if not isinstance(self.translation_provider, TranslationProviderType):
            raise TypeError("translation_provider must be a TranslationProviderType")
        if not isinstance(self.translation, TranslationProviderConfig):
            raise TypeError("translation must be a TranslationProviderConfig")
        if self.source_language is not None and not self.source_language.strip():
            raise ValueError("source_language must be non-empty or null")
        if not self.target_language.strip():
            raise ValueError("target_language must be non-empty")
        if not isinstance(self.no_cache, bool):
            raise TypeError("no_cache must be a boolean")
