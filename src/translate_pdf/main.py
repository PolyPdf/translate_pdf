"""Standalone application adapter showing how to call the translation SDK."""

import logging
from pathlib import Path

import psycopg2
from dotenv import dotenv_values

from translate_pdf.sdk.v1 import (
    DatabaseConfig,
    LlmModel,
    LlmOcrConfig,
    OCRConfig,
    OCRDpi,
    OCRLanguage,
    OcrProviderType,
    SdkConfig,
    Text2PdfConfig,
    TranslationProviderConfig,
    TranslationProviderType,
    TranslationSDK,
)
from translate_pdf.shared.config.model.constant import (
    DATABASE_CONNECTION_MAX_RETRIES,
    PROJECT_ROOT,
)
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
from translate_pdf.text2pdf.utils.final_pdf_cache import (
    build_final_pdf_cache_key,
    export_final_pdf,
)

logger = logging.getLogger("translate_pdf.main")

DOCUMENT_NAME = "COLORED_DRAWING_BOOK"
INPUT_DIRECTORY = Path("data/assets/input")
OUTPUT_DIRECTORY = Path("data/assets/output")
MODEL_NAME = LlmModel.OPENAI_GPT_6_LUNA
SOURCE_LANGUAGE = "jpn"
TARGET_LANGUAGE = "spa"
NO_CACHE = True
WRITE_ARTIFACTS = True
DEFAULT_OCR_DPI = OCRDpi.MEDIUM


def main() -> int:
    """Load local environment settings and return the application exit status."""
    configure_logging()
    try:
        settings = {
            key: value
            for key, value in dotenv_values(PROJECT_ROOT / ".env").items()
            if value is not None
        }
        database_config = DatabaseConfig.from_settings(settings)
        return _run_application(database_config, settings.get("API_KEY_LLM"))
    except Exception as error:
        # Exception messages may contain document text or configuration values.
        logger.exception(
            "Application failed error_type: %s",
            type(error).__name__,
        )
        return 1


def _run_application(
    database_config: DatabaseConfig,
    api_key: str | None,
) -> int:
    """Run the configured input document through the public SDK interface."""
    sdk_config = _build_sdk_config(api_key)
    run_path = generate_run_path(OUTPUT_DIRECTORY)
    configure_logging(run_path / RUN_LOG_FILE_NAME)
    file_context = FileContext.from_name(
        DOCUMENT_NAME,
        input_file_path=INPUT_DIRECTORY / f"{DOCUMENT_NAME}.pdf",
        output_path=OUTPUT_DIRECTORY,
    )
    app_config_summary = _summarize_sdk_config(sdk_config)
    write_initial_run_metadata(run_path, app_config_summary)
    logger.info("Run started config_summary: %s", app_config_summary)

    try:
        final_cache_key = build_final_pdf_cache_key(
            file_context.input_file_path,
            sdk_config,
        )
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

    sdk = TranslationSDK(
        database=database_config,
        config=sdk_config,
    )
    try:
        result = sdk.translate(
            file_context.input_file_path,
            artifact_directory=run_path,
            write_artifacts=WRITE_ARTIFACTS,
        )
    except psycopg2.OperationalError as error:
        _log_database_connection_error(error)
        return 1
    except Exception as error:
        logger.exception(
            "SDK translation failed error_type: %s",
            type(error).__name__,
        )
        return 1

    try:
        final_pdf_path = export_final_pdf(
            OUTPUT_DIRECTORY,
            final_cache_key,
            RenderedPdf(result.content, result.page_count),
        )
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        logger.exception(
            "Could not export translated PDF error_type: %s",
            type(error).__name__,
        )
        return 1

    if result.cache_hit:
        write_cached_run_metadata(run_path, app_config_summary, final_pdf_path)
        logger.info(
            "Final PDF cache reused artifact: %s; OCR, translation and rendering skipped",
            final_pdf_path.as_posix(),
        )
    else:
        logger.info("Text-to-PDF artifact written: %s", final_pdf_path.as_posix())
    return 0


def _build_sdk_config(api_key: str | None) -> SdkConfig:
    """Build typed SDK settings from the standalone command's constants."""
    api_key = api_key or None
    return SdkConfig(
        ocr_provider=OcrProviderType.LLM_OCR,
        ocr=OCRConfig(
            ocr_language=OCRLanguage.JAPANESE,
            ocr_dpi=DEFAULT_OCR_DPI,
            max_workers=2,
            llm_ocr=LlmOcrConfig(model=MODEL_NAME, api_key=api_key),
        ),
        text2pdf=Text2PdfConfig(
            preserve_style=True,
            fonts_directory=Path("fonts"),
        ),
        translation_provider=TranslationProviderType.LITELLM,
        translation=TranslationProviderConfig(model=MODEL_NAME, api_key=api_key),
        source_language=SOURCE_LANGUAGE,
        target_language=TARGET_LANGUAGE,
        no_cache=NO_CACHE,
    )


def _summarize_sdk_config(config: SdkConfig) -> dict[str, object]:
    """Return public run settings without API keys or other secrets."""
    return {
        "document": {
            "name": DOCUMENT_NAME,
            "sourceLanguage": config.source_language,
            "targetLanguage": config.target_language,
        },
        "paths": {
            "input": INPUT_DIRECTORY.as_posix(),
            "output": OUTPUT_DIRECTORY.as_posix(),
        },
        "noCache": config.no_cache,
        "writeArtifacts": WRITE_ARTIFACTS,
        "ocr": {
            "provider": config.ocr_provider.value,
            "language": config.ocr.ocr_language.value,
            "dpi": config.ocr.ocr_dpi.name.casefold(),
            "llm": config.ocr.llm_ocr.public_settings,
        },
        "translation": {
            "provider": config.translation_provider.value,
            **config.translation.public_settings,
        },
        "text2pdf": {
            "preserveStyle": config.text2pdf.preserve_style,
            "fontFamily": config.text2pdf.font_family,
            "fontSize": config.text2pdf.font_size,
        },
    }


def _log_database_connection_error(error: psycopg2.OperationalError) -> None:
    """Log a safe connection failure reason without exposing credentials."""
    logger.error(
        "Could not connect to the database after %s attempts; reason: %s",
        DATABASE_CONNECTION_MAX_RETRIES + 1,
        _database_connection_failure_reason(error),
    )


def _database_connection_failure_reason(error: psycopg2.OperationalError) -> str:
    """Classify common PostgreSQL connection failures for the local example."""
    message = str(error).casefold()
    if error.pgcode == "28P01" or "password authentication failed" in message:
        return "database credentials were rejected"
    if "could not translate host name" in message or "no such host" in message:
        return "DB_HOST could not be resolved"
    if "name or service not known" in message:
        return "DB_HOST could not be resolved"
    if "connection refused" in message:
        return "the database refused the connection; check DB_HOST and DB_PORT"
    if "timeout expired" in message or "timed out" in message:
        return "the database connection timed out; check network access and DB_PORT"
    if "ssl" in message or "certificate" in message:
        return "TLS negotiation failed; check DB_SSLMODE and certificate settings"
    if "no pg_hba.conf entry" in message:
        return "the database rejected this client address or TLS mode"
    return "check DB_HOST, DB_PORT, credentials, and TLS settings"


if __name__ == "__main__":
    raise SystemExit(main())
