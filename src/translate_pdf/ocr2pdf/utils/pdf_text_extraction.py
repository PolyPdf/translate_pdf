import logging
from collections.abc import Callable, Generator, Sequence
from contextlib import closing
from pathlib import Path
from time import perf_counter
from typing import BinaryIO

import psycopg2

from ...shared.database.model.cached_page import CachedPage
from ...shared.database.utils.document_repository import (
    begin_page_extractions,
    fail_page_extractions,
    get_pdf_page_count,
    load_cached_pages,
    save_page_extraction,
)
from ...shared.litellm.utils.token_usage import (
    TokenUsageCollector,
    track_token_usage,
)
from ...shared.model.extraction_quality import ExtractionQuality
from ...shared.model.page_extraction_method import PageExtractionMethod
from ..model.llm_ocr_response_error import LlmOcrResponseError
from ..model.metadata import Ocr2PdfMetadata, PageMetadata
from ..model.ocr_config import OCRConfig
from ..model.page_batch_result import TimedPageResult
from ..providers.ocr_provider import OcrProvider
from ..providers.page_range_ocr_worker import PageRangeOcrWorker
from .parallel_extraction import extract_parallel_pages, get_page_batch_size
from .step_report import write_step_reports

logger = logging.getLogger(__name__)


def _write_page_data(page_content: str, output: BinaryIO) -> None:
    output.write(page_content.encode(encoding="utf8"))
    output.write(bytes((12,)))


def _extract_serial_pages(
    input_path: Path,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
    page_numbers: Sequence[int],
) -> Generator[TimedPageResult]:
    if not page_numbers:
        return
    with closing(
        ocr_provider.extract_pages_for_numbers(input_path, ocr_config, page_numbers)
    ) as pages:
        while True:
            started_at = perf_counter()
            try:
                result = next(pages)
            except StopIteration:
                return
            yield TimedPageResult(result, perf_counter() - started_at)


def _track_page_token_usage(
    pages: Generator[TimedPageResult], token_usage: TokenUsageCollector
) -> Generator[TimedPageResult]:
    with track_token_usage(token_usage):
        yield from pages


def _parallel_extraction_parameters(
    provider_factory: Callable[[], PageRangeOcrWorker] | None,
    missing_page_count: int,
    max_workers: int,
) -> Callable[[], PageRangeOcrWorker] | None:
    if provider_factory is None:
        return None
    if missing_page_count <= 1:
        return None
    if max_workers <= 1:
        return None
    return provider_factory


def _write_available_pages(
    output_file: Path,
    page_content_by_number: dict[int, str],
) -> None:
    with output_file.open("wb") as output:
        for page_number in sorted(page_content_by_number):
            _write_page_data(page_content_by_number[page_number], output)


def process_pdf_text_extraction(
    input_path: Path,
    output_file: Path,
    run_id: int,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
    *,
    document_id: int,
    extraction_config_sha256: bytes,
    input_artifact_path: Path,
    no_cache: bool = False,
    write_artifacts: bool = True,
    run_log_path: Path | None = None,
) -> Ocr2PdfMetadata:
    started_at = perf_counter()
    page_metadata_by_number: dict[int, PageMetadata] = {}
    page_content_by_number: dict[int, str] = {}
    token_usage = TokenUsageCollector()
    ocr_attempted = False
    logger.info(
        "PDF text extraction started input: %s output: %s",
        input_path.as_posix(),
        output_file.as_posix(),
    )

    try:
        page_count, cached_pages = _read_cached_extractions(
            input_path,
            ocr_provider,
            document_id,
            extraction_config_sha256,
            no_cache,
        )
        for page_number, cached_page in cached_pages.items():
            page_content_by_number[page_number] = cached_page.page_content
            page_metadata_by_number[page_number] = cached_page.metadata
            ocr_attempted = (
                ocr_attempted
                or cached_page.extraction_method is not PageExtractionMethod.NATIVE
            )

        missing_page_numbers = [
            page_number
            for page_number in range(1, page_count + 1)
            if page_number not in cached_pages
        ]
        begin_page_extractions(
            document_id, missing_page_numbers, extraction_config_sha256
        )
        remaining_page_numbers = set(missing_page_numbers)
        logger.info(
            "PDF extraction cache reused_pages: %s missing_pages: %s total_pages: %s "
            "no_cache: %s",
            len(cached_pages),
            len(missing_page_numbers),
            page_count,
            no_cache,
        )

        pages = _extraction_pages(
            input_path,
            ocr_config,
            ocr_provider,
            missing_page_numbers,
            run_log_path,
            token_usage,
        )
        pages = _track_page_token_usage(pages, token_usage)
        with closing(pages):
            for timed_page in pages:
                result = timed_page.result
                if result.page_number not in remaining_page_numbers:
                    raise ValueError(
                        "OCR provider returned an unexpected or repeated page number"
                    )
                ocr_attempted = ocr_attempted or result.ocr_attempted
                metadata = _persist_page_extraction(
                    timed_page,
                    ocr_provider.name,
                    document_id,
                    extraction_config_sha256,
                    len(page_content_by_number) + 1,
                    page_count,
                )
                page_content_by_number[result.page_number] = result.text
                page_metadata_by_number[result.page_number] = metadata
                remaining_page_numbers.remove(result.page_number)

        if remaining_page_numbers or len(page_content_by_number) != page_count:
            raise RuntimeError("OCR extraction did not produce all PDF pages")
        if write_artifacts:
            _write_available_pages(output_file, page_content_by_number)
    except Exception as error:
        _write_extraction_failure(
            error,
            run_id,
            document_id,
            input_artifact_path,
            output_file,
            input_path,
            ocr_provider.name,
            page_metadata_by_number,
            page_content_by_number,
            ocr_attempted,
            started_at,
            token_usage,
            write_artifacts,
        )
        raise

    duration_seconds = perf_counter() - started_at
    logger.info(
        "PDF text extraction completed pages: %s ocr_attempted: %s output: %s",
        len(page_metadata_by_number),
        ocr_attempted,
        output_file.as_posix(),
    )
    return write_step_reports(
        run_id,
        document_id,
        input_artifact_path,
        output_file,
        _ordered_page_metadata(page_metadata_by_number),
        ocr_provider.name,
        duration_seconds,
        need_ocr=ocr_attempted,
        success=True,
        status="OK",
        error_list=[],
        token_usage=token_usage.snapshot(),
        write_artifacts=write_artifacts,
    )


def _read_cached_extractions(
    input_path: Path,
    ocr_provider: OcrProvider,
    document_id: int,
    extraction_config_sha256: bytes,
    no_cache: bool,
) -> tuple[int, dict[int, CachedPage]]:
    page_count = ocr_provider.get_page_count(input_path)
    if page_count is None or page_count < 1:
        page_count = get_pdf_page_count(input_path)
    cached_pages = (
        {}
        if no_cache
        else {
            page_number: cached_page
            for page_number, cached_page in load_cached_pages(
                document_id, extraction_config_sha256
            ).items()
            if 1 <= page_number <= page_count
        }
    )
    return page_count, cached_pages


def _extraction_pages(
    input_path: Path,
    ocr_config: OCRConfig,
    ocr_provider: OcrProvider,
    page_numbers: Sequence[int],
    run_log_path: Path | None,
    token_usage: TokenUsageCollector,
) -> Generator[TimedPageResult]:
    provider_factory = ocr_provider.parallel_worker_factory()
    parallel_factory = _parallel_extraction_parameters(
        provider_factory, len(page_numbers), ocr_config.max_workers
    )
    if parallel_factory is not None:
        logger.info(
            "PDF text extraction parallel workers: %s batch_pages: %s",
            min(ocr_config.max_workers, len(page_numbers)),
            get_page_batch_size(len(page_numbers), ocr_config.max_workers),
        )
        return extract_parallel_pages(
            input_path,
            page_numbers,
            ocr_config,
            parallel_factory,
            token_usage_collector=token_usage,
            log_file=run_log_path,
        )
    logger.info("PDF text extraction serial provider: %s", ocr_provider.name)
    return _extract_serial_pages(input_path, ocr_config, ocr_provider, page_numbers)


def _persist_page_extraction(
    timed_page: TimedPageResult,
    provider_name: str,
    document_id: int,
    extraction_config_sha256: bytes,
    progress: int,
    page_count: int,
) -> PageMetadata:
    result = timed_page.result
    logger.warning(
        "PDF page extracted page: %s provider: %s characters: %s "
        "spans: %s ocr_attempted: %s native_fallback: %s "
        "elapsed_seconds: %.3f progress: %s/%s",
        result.page_number,
        provider_name,
        sum(not character.isspace() for character in result.text),
        len(result.metadata),
        result.ocr_attempted,
        result.native_fallback,
        timed_page.duration_seconds,
        progress,
        page_count,
    )
    metadata = PageMetadata(page=result.page_number, text=result.metadata)
    if result.native_fallback:
        extraction_method = PageExtractionMethod.NATIVE_FALLBACK
    elif result.ocr_attempted:
        extraction_method = PageExtractionMethod.OCR
    else:
        extraction_method = PageExtractionMethod.NATIVE
    quality_status = (
        ExtractionQuality.LOW_CONFIDENCE
        if result.native_fallback
        else ExtractionQuality.PASSED
    )
    save_page_extraction(
        document_id,
        result.page_number,
        result.text,
        extraction_config_sha256,
        extraction_method,
        quality_status,
        metadata,
    )
    return metadata


def _ordered_page_metadata(
    page_metadata_by_number: dict[int, PageMetadata],
) -> list[PageMetadata]:
    return [page_metadata_by_number[number] for number in sorted(page_metadata_by_number)]


def _write_extraction_failure(
    error: Exception,
    run_id: int,
    document_id: int,
    input_artifact_path: Path,
    output_file: Path,
    input_path: Path,
    provider_name: str,
    page_metadata_by_number: dict[int, PageMetadata],
    page_content_by_number: dict[int, str],
    ocr_attempted: bool,
    started_at: float,
    token_usage: TokenUsageCollector,
    write_artifacts: bool,
) -> None:
    error_detail = (
        str(error) if isinstance(error, LlmOcrResponseError) else type(error).__name__
    )
    try:
        fail_page_extractions(document_id, error_detail)
    except psycopg2.Error as persistence_error:
        logger.exception(
            "Failed to store OCR page failure error_type: %s",
            type(persistence_error).__name__,
        )
    if write_artifacts and page_content_by_number:
        _write_available_pages(output_file, page_content_by_number)
    duration_seconds = perf_counter() - started_at
    logger.exception(
        "PDF text extraction failed input: %s output: %s error_type: %s",
        input_path.as_posix(),
        output_file.as_posix(),
        type(error).__name__,
    )
    write_step_reports(
        run_id,
        document_id,
        input_artifact_path,
        output_file,
        _ordered_page_metadata(page_metadata_by_number),
        provider_name,
        duration_seconds,
        need_ocr=ocr_attempted,
        success=False,
        status="ERROR",
        error_list=[error_detail],
        token_usage=token_usage.snapshot(),
        write_artifacts=write_artifacts,
    )
