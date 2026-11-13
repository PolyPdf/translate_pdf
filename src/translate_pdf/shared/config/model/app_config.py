from dataclasses import dataclass, field
from pathlib import Path

from ....ocr2pdf.model.ocr_config import OCRConfig
from ....ocr2pdf.model.ocr_provider_type import OcrProviderType
from ....translate.model.translation_provider_config import TranslationProviderConfig
from ....translate.model.translation_provider_type import TranslationProviderType
from ...file_context.model.constant import DEFAULT_INPUT_PATH
from ...output.model.constant import DEFAULT_OUTPUT_PATH
from .constant import DEFAULT_DOCUMENT_NAME, DEFAULT_TARGET_LANGUAGE


@dataclass(frozen=True)
class AppConfig:
    document_name: str = DEFAULT_DOCUMENT_NAME
    input_directory: Path = Path(DEFAULT_INPUT_PATH)
    output_directory: Path = Path(DEFAULT_OUTPUT_PATH)
    no_cache: bool = False
    ocr_provider: OcrProviderType = OcrProviderType.RAPIDOCR
    ocr: OCRConfig = field(default_factory=OCRConfig)
    translation_provider: TranslationProviderType = TranslationProviderType.LITELLM
    translation: TranslationProviderConfig = field(
        default_factory=TranslationProviderConfig
    )
    source_language: str | None = None
    target_language: str = DEFAULT_TARGET_LANGUAGE

    @classmethod
    def defaults(cls) -> AppConfig:
        return cls()
