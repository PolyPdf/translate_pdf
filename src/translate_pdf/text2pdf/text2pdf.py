import logging
from pathlib import Path
from time import perf_counter

from ..ocr2pdf.model.constant import OCR2PDF_FEATURE_NAME
from ..ocr2pdf.utils.metadata import deserialize_ocr_metadata
from ..shared.database.utils.run_repository import (
    get_processing_run_document_path,
    get_processing_run_path,
    get_processing_run_step_result,
)
from ..translate.model.constant import TRANSLATION_FEATURE_NAME
from ..translate.model.translation_provider_config import TranslationProviderConfig
from ..translate.utils.metadata import deserialize_translation_metadata
from .model.constant import TEXT2PDF_FILE_SUFFIX
from .model.text2pdf_config import Text2PdfConfig
from .utils.render_pdf import render_translated_pdf
from .utils.step_report import write_text2pdf_step_report

logger = logging.getLogger(__name__)


def run_text2pdf_step(
    run_id: int,
    config: Text2PdfConfig,
    translation_config: TranslationProviderConfig | None = None,
) -> Path:
    if translation_config is None:
        translation_config = TranslationProviderConfig()
    run_path = get_processing_run_path(run_id)
    output_file = run_path / f"{run_path.name}{TEXT2PDF_FILE_SUFFIX}"
    started_at = perf_counter()
    try:
        source_pdf = get_processing_run_document_path(run_id)
        ocr_metadata = deserialize_ocr_metadata(
            get_processing_run_step_result(run_id, OCR2PDF_FEATURE_NAME),
            run_id,
        )
        translation_metadata = deserialize_translation_metadata(
            get_processing_run_step_result(run_id, TRANSLATION_FEATURE_NAME)
        )
        render_translated_pdf(
            source_pdf,
            output_file,
            ocr_metadata,
            translation_metadata,
            config,
            translation_config,
        )
    except Exception as error:
        write_text2pdf_step_report(
            run_id,
            output_file,
            perf_counter() - started_at,
            success=False,
            error_list=[type(error).__name__],
        )
        raise

    duration_seconds = perf_counter() - started_at
    write_text2pdf_step_report(
        run_id,
        output_file,
        duration_seconds,
        success=True,
        error_list=[],
    )
    logger.info(
        "Text-to-PDF completed pages: %s elapsed_seconds: %.3f output: %s",
        len(translation_metadata.data),
        duration_seconds,
        output_file.as_posix(),
    )
    return output_file
