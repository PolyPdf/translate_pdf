import logging
from pathlib import Path

import psycopg2

# OCR2PDF step
from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.shared.config.model.app_config import AppConfig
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
        # Exception messages may contain document text or configuration values.
        logger.exception(
            "Application failed error_type: %s",
            type(error).__name__,
        )
        return 1


def _run_application() -> int:
    try:
        app_config = load_app_config()
    except AppConfigError as error:
        logger.exception(
            "Application config failed error_type: %s",
            type(error).__name__,
        )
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
        logger.exception("Input PDF rejected")
        return 1
    except (OSError, TypeError, ValueError, psycopg2.Error) as error:
        write_failed_run_metadata(
            run_path,
            app_config_summary,
            [f"Could not prepare final PDF cache ({type(error).__name__})"],
        )
        logger.exception("Could not prepare final PDF cache")
        return 1

    ocr_step = _run_ocr_step(
        app_config, file_context, run_path, app_config_summary
    )
    if ocr_step is None:
        return 1

    translation_step = _run_translation_step(app_config, ocr_step)
    if translation_step is None:
        return 1

    text2pdf_path = _run_text2pdf_step(
        app_config,
        file_context,
        ocr_step,
        final_cache_key,
    )
    if text2pdf_path is None:
        return 1
    logger.info("Text-to-PDF artifact written: %s", text2pdf_path)
    return 0


def _run_ocr_step(
    app_config: AppConfig,
    file_context: FileContext,
    run_path: Path,
    app_config_summary: dict[str, object],
) -> Ocr2PdfMetadata | None:
    provider = OcrProviderFactory.create(
        app_config.ocr_provider, app_config.ocr.llm_ocr
    )
    try:
        result = run_ocr2pdf_step(
            file_context,
            app_config.ocr,
            provider,
            no_cache=app_config.no_cache,
            write_artifacts=app_config.write_artifacts,
            run_path=run_path,
            app_config_summary=app_config_summary,
        )
    except psycopg2.OperationalError:
        _log_database_connection_error()
        return None
    except LlmOcrResponseError as error:
        logger.exception(
            "OCR step failed error_type: %s",
            type(error).__name__,
        )
        return None

    if not result.success:
        logger.error("step 1: OCR failed stopping here")
        return None
    logger.info(
        "OCR step result status: %s duration_seconds: %.3f pages: %s",
        result.status,
        result.duration_seconds,
        len(result.data),
    )
    return result


def _run_translation_step(
    app_config: AppConfig, ocr_step: Ocr2PdfMetadata
) -> TranslationMetadata | None:
    provider = TranslationProviderFactory.create(
        app_config.translation_provider, app_config.translation
    )
    try:
        result = run_translate_step(
            ocr_step.run_id,
            app_config.source_language or app_config.ocr.ocr_language.value,
            app_config.target_language,
            provider=provider,
            no_cache=app_config.no_cache,
            write_artifacts=app_config.write_artifacts,
        )
    except psycopg2.OperationalError:
        _log_database_connection_error()
        return None
    except Exception as error:
        if isinstance(error, TranslationRequestError):
            logger.exception(
                "Translation step failed error_type: %s",
                type(error).__name__,
            )
        else:
            logger.exception(
                "Translation step failed (%s). See run.json for details.",
                type(error).__name__,
            )
        return None

    logger.info(
        "Translation step result status: %s duration_seconds: %.3f pages: %s",
        result.status,
        result.duration_seconds,
        len(result.data),
    )
    return result


def _run_text2pdf_step(
    app_config: AppConfig,
    file_context: FileContext,
    ocr_step: Ocr2PdfMetadata,
    final_cache_key: str,
) -> Path | None:
    def persist_rendered_pdf(rendered: RenderedPdf) -> None:
        _persist_final_pdf_cache(
            app_config, file_context, ocr_step.run_id, final_cache_key, rendered
        )

    try:
        return run_text2pdf_step(
            ocr_step.run_id,
            app_config.text2pdf,
            app_config.translation,
            document_type=DocumentType.MANGA,
            layout_config=app_config.ocr.llm_ocr,
            on_rendered_pdf=persist_rendered_pdf,
            write_artifacts=app_config.write_artifacts,
        )
    except psycopg2.OperationalError:
        _log_database_connection_error()
    except Exception as error:
        if isinstance(error, Text2PdfError):
            logger.exception(
                "Text-to-PDF step failed error_type: %s",
                type(error).__name__,
            )
        else:
            logger.exception(
                "Text-to-PDF step failed (%s). See run.json for details.",
                type(error).__name__,
            )
    return None


def _persist_final_pdf_cache(
    app_config: AppConfig,
    file_context: FileContext,
    run_id: int,
    final_cache_key: str,
    rendered: RenderedPdf,
) -> None:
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
            run_id,
            rendered,
            settings,
        )
    except (OSError, RuntimeError, TypeError, ValueError, psycopg2.Error):
        logger.exception("Completed PDF could not be cached")


def _log_database_connection_error() -> None:
    logger.exception(
        "Could not connect to the database after %s attempts",
        DATABASE_CONNECTION_MAX_RETRIES + 1,
    )


if __name__ == "__main__":
    raise SystemExit(main())
