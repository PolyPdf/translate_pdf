import logging
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

from ..ocr2pdf.model.constant import OCR2PDF_FEATURE_NAME
from ..ocr2pdf.utils.metadata import deserialize_ocr_metadata
from ..shared.database.utils.run_repository import (
    get_processing_run_document_path,
    get_processing_run_path,
    get_processing_run_step_result,
)
from ..shared.database.utils.text2pdf_repository import save_text2pdf_page_plan
from ..shared.document.model.document_type import DocumentType
from ..shared.litellm.model.llm_config import LlmConfig
from ..shared.litellm.utils.token_usage import TokenUsageCollector, track_token_usage
from ..translate.model.constant import TRANSLATION_FEATURE_NAME
from ..translate.model.translation_provider_config import TranslationProviderConfig
from ..translate.utils.metadata import deserialize_translation_metadata
from .model.constant import TEXT2PDF_FILE_SUFFIX
from .model.rendered_pdf import RenderedPdf
from .model.text2pdf_config import Text2PdfConfig
from .utils.error_details import describe_text2pdf_error
from .utils.final_pdf_cache import public_settings
from .utils.font_evaluator import resolve_font_llm_config
from .utils.render_pdf import render_translated_pdf
from .utils.step_report import write_text2pdf_step_report

logger = logging.getLogger(__name__)


def run_text2pdf_step(
    run_id: int,
    config: Text2PdfConfig,
    translation_config: TranslationProviderConfig | None = None,
    *,
    document_type: DocumentType = DocumentType.MANGA,
    layout_config: LlmConfig | None = None,
    layout_cache_enabled: bool = True,
    on_rendered_pdf: Callable[[RenderedPdf], None] | None = None,
    write_artifacts: bool = True,
    run_path: Path | None = None,
    source_pdf_path: Path | None = None,
) -> Path:
    if translation_config is None:
        translation_config = TranslationProviderConfig()
    started_at = perf_counter()
    token_usage = TokenUsageCollector()
    output_file: Path | None = None
    phase = "load run"
    active_llm = (
        config.layout or config.llm or layout_config or translation_config
        if document_type.uses_visual_layout
        else resolve_font_llm_config(config, translation_config)
    )
    try:
        active_run_path = run_path or get_processing_run_path(run_id)
        output_file = active_run_path / f"{active_run_path.name}{TEXT2PDF_FILE_SUFFIX}"
        phase = "load source document"
        source_pdf = source_pdf_path or get_processing_run_document_path(run_id)
        phase = "load OCR metadata"
        ocr_metadata = deserialize_ocr_metadata(
            get_processing_run_step_result(run_id, OCR2PDF_FEATURE_NAME),
            run_id,
        )
        phase = "load translation metadata"
        translation_metadata = deserialize_translation_metadata(
            get_processing_run_step_result(run_id, TRANSLATION_FEATURE_NAME)
        )
        phase = "render PDF"
        with track_token_usage(token_usage):
            rendered = render_translated_pdf(
                source_pdf,
                output_file,
                ocr_metadata,
                translation_metadata,
                config,
                translation_config,
                document_type=document_type,
                layout_config=layout_config,
                layout_cache_enabled=layout_cache_enabled,
                on_page_plan=lambda number, plan: save_text2pdf_page_plan(
                    run_id, number, plan
                ),
            )
        duration_seconds = perf_counter() - started_at
        phase = "write step report"
        write_text2pdf_step_report(
            run_id,
            output_file,
            duration_seconds,
            success=True,
            error_list=[],
            result={
                "document_type": document_type.value,
                "config": public_settings(config),
                "page_count": rendered.page_count,
                **(
                    {"output_file": output_file.as_posix()}
                    if write_artifacts
                    else {}
                ),
            },
            token_usage=token_usage.snapshot(),
            write_artifacts=write_artifacts,
        )
        phase = "publish PDF cache"
        if on_rendered_pdf is not None:
            on_rendered_pdf(rendered)
    except Exception as error:
        failure = describe_text2pdf_error(error, phase=phase, model=active_llm.model)
        try:
            write_text2pdf_step_report(
                run_id,
                output_file,
                perf_counter() - started_at,
                success=False,
                error_list=[str(failure)],
                result={
                    "document_type": document_type.value,
                    "config": public_settings(config),
                    "error": failure.details,
                },
                token_usage=token_usage.snapshot(),
                write_artifacts=write_artifacts,
            )
        except Exception as reporting_error:
            # A failed report must never replace the original processing error.
            logger.exception(
                "Could not write Text-to-PDF failure report run_id: %s error_type: %s",
                run_id,
                type(reporting_error).__name__,
            )
        if failure is error:
            raise
        raise failure from error
    logger.info(
        "Text-to-PDF completed pages: %s elapsed_seconds: %.3f output: %s",
        len(translation_metadata.data),
        duration_seconds,
        output_file.as_posix(),
    )
    return output_file
