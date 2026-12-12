from dataclasses import dataclass, field
from pathlib import Path

from ....ocr2pdf.model.ocr_config import OCRConfig
from ....ocr2pdf.model.ocr_provider_type import OcrProviderType
from ....text2pdf.model.text2pdf_config import Text2PdfConfig
from ....translate.model.translation_provider_config import TranslationProviderConfig
from ....translate.model.translation_provider_type import TranslationProviderType
from ...file_context.model.constant import DEFAULT_INPUT_PATH
from ...language.model.language import Language
from ...output.model.constant import DEFAULT_OUTPUT_PATH
from .constant import DEFAULT_DOCUMENT_NAME, DEFAULT_TARGET_LANGUAGE
from .end2end_config import End2EndConfig


@dataclass(frozen=True)
class AppConfig:
    document_name: str = DEFAULT_DOCUMENT_NAME
    input_directory: Path = Path(DEFAULT_INPUT_PATH)
    output_directory: Path = Path(DEFAULT_OUTPUT_PATH)
    no_cache: bool = False
    write_artifacts: bool = True
    ocr_provider: OcrProviderType = OcrProviderType.RAPIDOCR
    ocr: OCRConfig = field(default_factory=OCRConfig)
    text2pdf: Text2PdfConfig = field(default_factory=Text2PdfConfig)
    translation_provider: TranslationProviderType = TranslationProviderType.LITELLM
    translation: TranslationProviderConfig = field(
        default_factory=TranslationProviderConfig
    )
    source_language: Language | None = None
    target_language: Language = DEFAULT_TARGET_LANGUAGE
    end2end: End2EndConfig = field(default_factory=End2EndConfig)

    @classmethod
    def defaults(cls) -> AppConfig:
        return cls()
