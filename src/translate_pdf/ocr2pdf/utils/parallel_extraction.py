from collections.abc import Callable, Generator
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter

from ...shared.logging.utils.logging_config import configure_logging
from ..model.constant import (
    MAX_IN_FLIGHT_BATCHES_PER_WORKER,
    PAGE_BATCH_SIZE,
)
from ..model.ocr_config import OCRConfig
from ..model.page_batch_result import PageBatchResult, TimedPageResult
from ..providers.page_range_ocr_worker import PageRangeOcrWorker

_worker_provider: PageRangeOcrWorker | None = None


def _initialize_worker(
    input_path: Path,
    provider_factory: Callable[[], PageRangeOcrWorker],
    ocr_config: OCRConfig,
) -> None:
    global _worker_provider

    configure_logging()
    _worker_provider = provider_factory()
    _worker_provider.open_page_source(input_path, ocr_config)


def _extract_batch(start: int, stop: int) -> PageBatchResult:
    provider = _worker_provider
    if provider is None:
        raise RuntimeError("OCR worker was not initialized")

    pages: list[TimedPageResult] = []
    for page_index in range(start, stop):
        started_at = perf_counter()
        try:
            result = provider.extract_page_index(page_index)
            if result.page_number != page_index + 1:
                raise ValueError("OCR provider returned an unexpected page number")
        except Exception as error:  # noqa: BLE001
            return PageBatchResult(pages, error)
        pages.append(TimedPageResult(result, perf_counter() - started_at))
    return PageBatchResult(pages)


def extract_parallel_pages(
    input_path: Path,
    page_count: int,
    ocr_config: OCRConfig,
    provider_factory: Callable[[], PageRangeOcrWorker],
) -> Generator[TimedPageResult]:
    worker_count = min(ocr_config.max_workers, page_count)
    max_in_flight = worker_count * MAX_IN_FLIGHT_BATCHES_PER_WORKER
    executor = ProcessPoolExecutor(
        max_workers=worker_count,
        mp_context=get_context("spawn"),
        initializer=_initialize_worker,
        initargs=(input_path, provider_factory, ocr_config),
    )
    pending: dict[Future[PageBatchResult], int] = {}
    ready: dict[int, PageBatchResult] = {}
    next_submit_start = 0
    next_write_start = 0
    failure_start: int | None = None

    try:
        while next_write_start < page_count:
            while (
                failure_start is None
                and next_submit_start < page_count
                and len(pending) + len(ready) < max_in_flight
            ):
                start = next_submit_start
                stop = min(start + PAGE_BATCH_SIZE, page_count)
                pending[executor.submit(_extract_batch, start, stop)] = start
                next_submit_start = stop

            batch = ready.pop(next_write_start, None)
            if batch is not None:
                yield from batch.pages
                if batch.error is not None:
                    raise batch.error
                expected_count = min(PAGE_BATCH_SIZE, page_count - next_write_start)
                if len(batch.pages) != expected_count:
                    raise RuntimeError("OCR worker returned an incomplete page batch")
                next_write_start += expected_count
                continue

            if not pending:
                raise RuntimeError("OCR worker did not return the next page batch")

            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                start = pending.pop(future)
                try:
                    result = future.result()
                except Exception as error:  # noqa: BLE001 - report worker crashes
                    result = PageBatchResult([], error)
                ready[start] = result
                if result.error is not None:
                    failure_start = (
                        start if failure_start is None else min(failure_start, start)
                    )
    finally:
        for future in pending:
            future.cancel()
        executor.shutdown(wait=True, cancel_futures=True)
