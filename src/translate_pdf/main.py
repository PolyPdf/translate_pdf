import logging

import psycopg2

# OCR2PDF step
from translate_pdf.ocr2pdf.model.constant import DEFAULT_OCR_WORKERS
from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_dpi import OCRDpi
from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage
from translate_pdf.ocr2pdf.model.ocr_provider_type import OcrProviderType
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory

# Shared dependencies
from translate_pdf.shared.config.model.constant import (
    DATABASE_CONNECTION_MAX_RETRIES,
)
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.logging.utils.logging_config import configure_logging
from translate_pdf.translate.model.metadata import TranslationMetadata
from translate_pdf.translate.model.translation_provider_type import (
    TranslationProviderType,
)
from translate_pdf.translate.model.translation_request_error import (
    TranslationRequestError,
)
from translate_pdf.translate.providers.translation_provider_factory import (
    TranslationProviderFactory,
)

# Translation step
from translate_pdf.translate.translate import run_translate_step

logger = logging.getLogger(__name__)


def main() -> int:
    configure_logging()
    file_context = FileContext.from_name(
        # "READABLE_MEDICINE"
        # "READABLE_SOCRATES"
        # "BOOK_INDEX"
        # "MULTIPLE_PAGE"
        "MULTIPLE_PAGE_SCANNED"
        # "FULL_BOOK"
    )

    # OCR Step
    ocr_config = OCRConfig(
        ocr_language=OCRLanguage.JAPANESE,
        ocr_dpi=OCRDpi.MEDIUM,
        max_workers=DEFAULT_OCR_WORKERS,
    )

    provider = OcrProviderFactory.create(OcrProviderType.RAPIDOCR)
    try:
        ocr_step: Ocr2PdfMetadata = run_ocr2pdf_step(
            file_context, ocr_config, provider
        )
    except psycopg2.OperationalError as error:
        logger.error(
            "Could not connect to the database after %s attempts: %s",
            DATABASE_CONNECTION_MAX_RETRIES + 1,
            error,
        )
        return 1

    if not ocr_step.success:
        logger.error("step 1: OCR failed stopping here")
        return 1

    logger.info(
        "OCR step result status: %s duration_seconds: %.3f pages: %s",
        ocr_step.status,
        ocr_step.duration_seconds,
        len(ocr_step.data),
    )

    # Translation step
    translation_provider = TranslationProviderFactory.create(
        TranslationProviderType.LITELLM
    )
    try:
        translation_step: TranslationMetadata = run_translate_step(
            ocr_step,
            ocr_config.ocr_language.value,
            OCRLanguage.SPANISH.value,
            provider=translation_provider,
        )
    except psycopg2.OperationalError as error:
        logger.error(
            "Could not connect to the database after %s attempts: %s",
            DATABASE_CONNECTION_MAX_RETRIES + 1,
            error,
        )
        return 1
    except Exception as error:  # noqa: BLE001
        if isinstance(error, TranslationRequestError):
            logger.error("Translation step failed: %s", error)
        else:
            logger.error(
                "Translation step failed (%s). See run.json for details.",
                type(error).__name__,
            )
        return 1

    logger.info(
        "Translation step result status: %s duration_seconds: %.3f pages: %s",
        translation_step.status,
        translation_step.duration_seconds,
        len(translation_step.data),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
