import logging
from collections.abc import Callable, Generator
from contextlib import closing
from pathlib import Path
from time import perf_counter
from typing import BinaryIO

from ..model.constant import PAGE_BATCH_SIZE
from ..model.metadata import Ocr2PdfMetadata, PageMetadata
from ..model.ocr_config import OCRConfig
from ..model.ocr_result import OcrResult
from ..model.page_batch_result import TimedPageResult
from ..providers.ocr_provider import OcrProvider
from ..providers.page_range_ocr_worker import PageRangeOcrWorker
from .parallel_extraction import extract_parallel_pages
from .step_report import write_step_reports

logger = logging.getLogger(__name__)


def _write_page_data(
    result: OcrResult,
    output: BinaryIO,
) -> PageMetadata:
    output.write(result.text.encode(encoding="utf8"))
    output.write(bytes((12,)))
    return PageMetadata(page=result.page_number, text=result.metadata)


def _extract_serial_pages(
    input_path: Path,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
) -> Generator[TimedPageResult]:
    with closing(ocr_provider.extract_pages(input_path, ocr_config)) as pages:
        while True:
            started_at = perf_counter()
            try:
                result = next(pages)
            except StopIteration:
                return
            yield TimedPageResult(result, perf_counter() - started_at)


def _parallel_extraction_parameters(
    provider_factory: Callable[[], PageRangeOcrWorker] | None,
    page_count: int | None,
    max_workers: int,
) -> tuple[Callable[[], PageRangeOcrWorker], int] | None:
    if provider_factory is None or page_count is None:
        return None
    if page_count <= 1:
        return None
    if max_workers <= 1:
        return None
    return provider_factory, page_count


def process_pdf_text_extraction(
    input_path: Path,
    run_path: Path,
    output_file: Path,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
) -> Ocr2PdfMetadata:
    started_at = perf_counter()
    page_metadata: list[PageMetadata] = []
    ocr_attempted = False
    logger.info(
        "PDF text extraction started input: %s output: %s",
        input_path.as_posix(),
        output_file.as_posix(),
    )

    try:
        provider_factory = ocr_provider.parallel_worker_factory()
        page_count = (
            ocr_provider.get_page_count(input_path)
            if provider_factory is not None
            else None
        )

        parallel_parameters = _parallel_extraction_parameters(
            provider_factory, page_count, ocr_config.max_workers
        )
        if parallel_parameters is not None:
            worker_factory, parallel_page_count = parallel_parameters
            pages = extract_parallel_pages(
                input_path,
                parallel_page_count,
                ocr_config,
                worker_factory,
            )
            logger.info(
                "PDF text extraction parallel workers: %s batch_pages: %s",
                min(ocr_config.max_workers, parallel_page_count),
                PAGE_BATCH_SIZE,
            )
        else:
            pages = _extract_serial_pages(input_path, ocr_config, ocr_provider)
            logger.info("PDF text extraction serial provider: %s", ocr_provider.name)

        with output_file.open("wb") as out, closing(pages):
            for timed_page in pages:
                result = timed_page.result
                logger.warning(
                    "PDF page extracted page: %s provider: %s characters: %s "
                    "spans: %s ocr_attempted: %s native_fallback: %s "
                    "elapsed_seconds: %.3f progress: %s/%s",
                    result.page_number,
                    ocr_provider.name,
                    sum(not character.isspace() for character in result.text),
                    len(result.metadata),
                    result.ocr_attempted,
                    result.native_fallback,
                    timed_page.duration_seconds,
                    len(page_metadata) + 1,
                    page_count if page_count is not None else "?",
                )
                ocr_attempted = ocr_attempted or result.ocr_attempted
                page_metadata.append(_write_page_data(result, out))
    except Exception as error:
        duration_seconds = perf_counter() - started_at
        logger.error(
            "PDF text extraction failed input: %s output: %s error_type: %s",
            input_path.as_posix(),
            output_file.as_posix(),
            type(error).__name__,
        )
        write_step_reports(
            run_path,
            input_path,
            output_file,
            page_metadata,
            ocr_provider.name,
            duration_seconds,
            need_ocr=ocr_attempted,
            success=False,
            status="ERROR",
            error_list=[type(error).__name__],
        )
        raise
    else:
        duration_seconds = perf_counter() - started_at
        logger.info(
            "PDF text extraction completed pages: %s ocr_attempted: %s output: %s",
            len(page_metadata),
            ocr_attempted,
            output_file.as_posix(),
        )
        return write_step_reports(
            run_path,
            input_path,
            output_file,
            page_metadata,
            ocr_provider.name,
            duration_seconds,
            need_ocr=ocr_attempted,
            success=True,
            status="OK",
            error_list=[],
        )
