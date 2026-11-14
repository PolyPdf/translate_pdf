import logging

import psycopg2

# OCR2PDF step
from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.shared.config.model.app_config_error import AppConfigError

# Shared dependencies
from translate_pdf.shared.config.model.constant import (
    DATABASE_CONNECTION_MAX_RETRIES,
)
from translate_pdf.shared.config.utils.app_config import load_app_config
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.logging.utils.logging_config import configure_logging
from translate_pdf.text2pdf.text2pdf import run_text2pdf_step
from translate_pdf.translate.model.metadata import TranslationMetadata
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
    try:
        app_config = load_app_config()
    except AppConfigError as error:
        logger.error("Application config failed: %s", error)
        return 1

    file_context = FileContext.from_name(
        app_config.document_name,
        input_file_path=(
            app_config.input_directory / f"{app_config.document_name}.pdf"
        ),
        output_path=app_config.output_directory,
    )

    # OCR Step
    ocr_config = app_config.ocr
    provider = OcrProviderFactory.create(
        app_config.ocr_provider,
        app_config.ocr.llm_ocr,
    )
    try:
        ocr_step: Ocr2PdfMetadata = run_ocr2pdf_step(
            file_context, ocr_config, provider, no_cache=app_config.no_cache
        )
    except psycopg2.OperationalError as error:
        logger.error(
            "Could not connect to the database after %s attempts: %s",
            DATABASE_CONNECTION_MAX_RETRIES + 1,
            error,
        )
        return 1
    except LlmOcrResponseError as error:
        logger.error("OCR step failed: %s. See run.json for details.", error)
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
        app_config.translation_provider, app_config.translation
    )
    try:
        translation_step: TranslationMetadata = run_translate_step(
            ocr_step.run_id,
            app_config.source_language or ocr_config.ocr_language.value,
            app_config.target_language,
            provider=translation_provider,
            no_cache=app_config.no_cache,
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

    try:
        text2pdf_path = run_text2pdf_step(
            ocr_step.run_id,
            app_config.text2pdf,
            app_config.translation,
        )
    except psycopg2.OperationalError as error:
        logger.error(
            "Could not connect to the database after %s attempts: %s",
            DATABASE_CONNECTION_MAX_RETRIES + 1,
            error,
        )
        return 1
    except Exception as error:  # noqa: BLE001
        logger.error(
            "Text-to-PDF step failed (%s). See run.json for details.",
            type(error).__name__,
        )
        return 1

    logger.info("Text-to-PDF artifact written: %s", text2pdf_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
