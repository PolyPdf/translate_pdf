import logging
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from translate_pdf.ocr2pdf.ocr2pdf import run_ocr2pdf_step
from translate_pdf.ocr2pdf.providers.ocr_provider_factory import OcrProviderFactory
from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.config.utils.app_config import summarize_app_config
from translate_pdf.shared.database.utils.run_repository import get_processing_run_steps
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.text2pdf.text2pdf import run_text2pdf_step
from translate_pdf.translate.providers.translation_provider_factory import (
    TranslationProviderFactory,
)
from translate_pdf.translate.translate import run_translate_step

from ..model.benchmark_case import BenchmarkCase
from ..model.pipeline_result import PipelineResult
from .exports import export_pdf
from .repository import link_run, save_pdf

logger = logging.getLogger(__name__)


def run_pipeline(
    case: BenchmarkCase,
    config: AppConfig,
    output: Path,
    attempt_id: int,
    exported_pdf: Path,
    run_pdf: Path | None = None,
    log_file: Path | None = None,
) -> PipelineResult:
    config = replace(
        config,
        document_name=case.name,
        input_directory=case.pdf.parent,
        output_directory=output,
        source_language=case.source_language.value,
        target_language=config.end2end.final_language,
        ocr=replace(config.ocr, ocr_language=case.source_language),
        no_cache=True,
        write_artifacts=False,
    )
    started = perf_counter()
    run_id: int | None = None
    ocr = None
    translation = None
    pdf: bytes | None = None
    errors: list[str] = []
    success = False

    def persist(rendered: RenderedPdf) -> None:
        nonlocal pdf
        save_pdf(attempt_id, rendered.content)
        pdf = rendered.content
        export_pdf(
            (exported_pdf, run_pdf) if run_pdf is not None else (exported_pdf,),
            rendered.content,
        )

    try:
        ocr = run_ocr2pdf_step(
            FileContext(case.name, case.pdf, output),
            config.ocr,
            OcrProviderFactory.create(config.ocr_provider, config.ocr.llm_ocr),
            no_cache=True,
            write_artifacts=False,
            run_path=output,
            app_config_summary=summarize_app_config(config),
            run_log_path=log_file,
        )
        run_id = ocr.run_id
        link_run(attempt_id, run_id)
        if not ocr.success:
            raise RuntimeError("OCR did not complete")
        translation = run_translate_step(
            run_id,
            case.source_language.value,
            config.end2end.final_language,
            provider=TranslationProviderFactory.create(
                config.translation_provider, config.translation
            ),
            no_cache=True,
            write_artifacts=False,
        )
        if not translation.success:
            raise RuntimeError("Translation did not complete")
        run_text2pdf_step(
            run_id,
            config.text2pdf,
            config.translation,
            layout_config=config.ocr.llm_ocr,
            on_rendered_pdf=persist,
            write_artifacts=False,
        )
        success = pdf is not None
    except Exception as error:  # noqa: BLE001 - preserve failed attempts and continue the suite
        # Provider exceptions can include document contents; persist only the type.
        errors.append(f"Pipeline failed: {type(error).__name__}")
        logger.error(
            "End-to-end pipeline failed case: %s error_type: %s",
            case.name,
            type(error).__name__,
        )
    elapsed = perf_counter() - started
    steps = get_processing_run_steps(run_id) if run_id is not None else []
    return PipelineResult(
        run_id, success, elapsed, ocr, translation, pdf, steps, errors
    )
