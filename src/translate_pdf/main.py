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
from translate_pdf.shared.config.utils.app_config import (
    load_app_config,
    summarize_app_config,
)
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.logging.utils.logging_config import configure_logging
from translate_pdf.shared.output.utils.output import generate_run_path
from translate_pdf.shared.pdf.model.pdf_validation_error import PdfValidationError
from translate_pdf.shared.write_run_metadata.model.constant import RUN_LOG_FILE_NAME
from translate_pdf.shared.write_run_metadata.utils.run_metadata import (
    write_cached_run_metadata,
    write_failed_run_metadata,
    write_initial_run_metadata,
)
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.text2pdf.model.text2pdf_error import Text2PdfError
from translate_pdf.text2pdf.text2pdf import run_text2pdf_step
from translate_pdf.text2pdf.utils.final_pdf_cache import (
    build_final_pdf_cache_key,
    build_final_pdf_cache_settings,
    find_cached_final_pdf,
    hash_final_pdf_cache_settings,
    store_final_pdf,
)
from translate_pdf.translate.model.metadata import TranslationMetadata
from translate_pdf.translate.model.translation_request_error import (
    TranslationRequestError,
)
from translate_pdf.translate.providers.translation_provider_factory import (
    TranslationProviderFactory,
)

# Translation step
from translate_pdf.translate.translate import run_translate_step

logger = logging.getLogger("translate_pdf.main")


def main() -> int:
    configure_logging()
    try:
        return _run_application()
    except Exception as error:
        logger.exception("Application failed error_type: %s", type(error).__name__)
        return 1


def _run_application() -> int:
    try:
        app_config = load_app_config()
    except AppConfigError as error:
        logger.error("Application config failed: %s", error)
        return 1

    run_path = generate_run_path(app_config.output_directory)
    configure_logging(run_path / RUN_LOG_FILE_NAME)
    app_config_summary = summarize_app_config(app_config)
    write_initial_run_metadata(run_path, app_config_summary)
    logger.info("Run started config_summary: %s", app_config_summary)

    file_context = FileContext.from_name(
        app_config.document_name,
        input_file_path=(
            app_config.input_directory / f"{app_config.document_name}.pdf"
        ),
        output_path=app_config.output_directory,
    )

    try:
        final_cache_key = build_final_pdf_cache_key(
            file_context.input_file_path, app_config
        )
        if not app_config.no_cache:
            cached_pdf = find_cached_final_pdf(
                app_config.output_directory, final_cache_key
            )
            if cached_pdf is not None:
                write_cached_run_metadata(
                    run_path,
                    app_config_summary,
                    cached_pdf,
                )
                logger.info(
                    "Final PDF cache reused artifact: %s; OCR, translation and rendering skipped",
                    cached_pdf.as_posix(),
                )
                return 0
    except PdfValidationError as error:
        write_failed_run_metadata(run_path, app_config_summary, [str(error)])
        logger.error("Input PDF rejected: %s", error)
        return 1
    except (OSError, TypeError, ValueError, psycopg2.Error) as error:
        write_failed_run_metadata(
            run_path,
            app_config_summary,
            [f"Could not prepare final PDF cache ({type(error).__name__})"],
        )
        logger.error(
            "Could not prepare final PDF cache error_type: %s", type(error).__name__
        )
        return 1

    # OCR Step
    ocr_config = app_config.ocr
    provider = OcrProviderFactory.create(
        app_config.ocr_provider,
        app_config.ocr.llm_ocr,
    )
    try:
        ocr_step: Ocr2PdfMetadata = run_ocr2pdf_step(
            file_context,
            ocr_config,
            provider,
            no_cache=app_config.no_cache,
            write_artifacts=app_config.write_artifacts,
            run_path=run_path,
            app_config_summary=app_config_summary,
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
            write_artifacts=app_config.write_artifacts,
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

    def persist_rendered_pdf(rendered: RenderedPdf) -> None:
        try:
            settings = build_final_pdf_cache_settings(
                file_context.input_file_path, app_config
            )
            if hash_final_pdf_cache_settings(settings) != final_cache_key:
                logger.warning(
                    "Final PDF cache not stored because input or font assets changed during the run"
                )
                return
            store_final_pdf(
                app_config.output_directory,
                final_cache_key,
                ocr_step.run_id,
                rendered,
                settings,
            )
        except (OSError, RuntimeError, TypeError, ValueError, psycopg2.Error) as error:
            logger.warning(
                "Completed PDF could not be cached error_type: %s", type(error).__name__
            )

    try:
        text2pdf_path = run_text2pdf_step(
            ocr_step.run_id,
            app_config.text2pdf,
            app_config.translation,
            document_type=DocumentType.MANGA,
            layout_config=app_config.ocr.llm_ocr,
            on_rendered_pdf=persist_rendered_pdf,
            write_artifacts=app_config.write_artifacts,
        )
    except psycopg2.OperationalError as error:
        logger.error(
            "Could not connect to the database after %s attempts: %s",
            DATABASE_CONNECTION_MAX_RETRIES + 1,
            error,
        )
        return 1
    except Exception as error:  # noqa: BLE001
        if isinstance(error, Text2PdfError):
            logger.error(
                "Text-to-PDF step failed: %s. See run.json for details.", error
            )
        else:
            logger.error(
                "Text-to-PDF step failed (%s). See run.json for details.",
                type(error).__name__,
            )
        return 1

    logger.info("Text-to-PDF artifact written: %s", text2pdf_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
