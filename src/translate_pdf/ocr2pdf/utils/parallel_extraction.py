from collections.abc import Callable, Generator, Sequence
from concurrent.futures import (
    FIRST_COMPLETED,
    CancelledError,
    Future,
    ProcessPoolExecutor,
    wait,
)
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter

import pymupdf
from litellm.exceptions import APIError

from ...shared.litellm.utils.token_usage import (
    TokenUsageCollector,
    empty_token_usage,
    track_token_usage,
)
from ...shared.logging.utils.logging_config import configure_logging
from ..model.constant import (
    MAX_IN_FLIGHT_BATCHES_PER_WORKER,
    PAGE_BATCH_SIZE,
)
from ..model.ocr_config import OCRConfig
from ..model.page_batch_result import PageBatchResult, TimedPageResult
from ..providers.page_range_ocr_worker import PageRangeOcrWorker

_worker_provider: PageRangeOcrWorker | None = None


def get_page_batch_size(page_count: int, max_workers: int) -> int:
    return min(PAGE_BATCH_SIZE, max(1, page_count // max_workers))


def _initialize_worker(
    input_path: Path,
    provider_factory: Callable[[], PageRangeOcrWorker],
    ocr_config: OCRConfig,
    log_file: Path | None,
) -> None:
    global _worker_provider

    configure_logging(log_file)
    _worker_provider = provider_factory()
    _worker_provider.open_page_source(input_path, ocr_config)


def _extract_batch(page_indices: list[int]) -> PageBatchResult:
    provider = _worker_provider
    if provider is None:
        raise RuntimeError("OCR worker was not initialized")

    pages: list[TimedPageResult] = []
    with track_token_usage() as token_usage:
        for page_index in page_indices:
            started_at = perf_counter()
            try:
                result = provider.extract_page_index(page_index)
                if result.page_number != page_index + 1:
                    raise ValueError("OCR provider returned an unexpected page number")
            except (
                APIError,
                AssertionError,
                ImportError,
                IndexError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
                pymupdf.mupdf.FzErrorBase,
            ) as error:
                return PageBatchResult(pages, token_usage.snapshot(), error)
            pages.append(TimedPageResult(result, perf_counter() - started_at))
    return PageBatchResult(pages, token_usage=token_usage.snapshot())


def extract_parallel_pages(
    input_path: Path,
    page_numbers: Sequence[int],
    ocr_config: OCRConfig,
    provider_factory: Callable[[], PageRangeOcrWorker],
    *,
    token_usage_collector: TokenUsageCollector | None = None,
    log_file: Path | None = None,
) -> Generator[TimedPageResult]:
    if not page_numbers:
        return
    page_indices = [page_number - 1 for page_number in page_numbers]
    worker_count = min(ocr_config.max_workers, len(page_indices))
    batch_size = get_page_batch_size(len(page_indices), worker_count)
    page_batches = [
        page_indices[start : start + batch_size]
        for start in range(0, len(page_indices), batch_size)
    ]
    max_in_flight = worker_count * MAX_IN_FLIGHT_BATCHES_PER_WORKER
    executor = ProcessPoolExecutor(
        max_workers=worker_count,
        mp_context=get_context("spawn"),
        initializer=_initialize_worker,
        initargs=(input_path, provider_factory, ocr_config, log_file),
    )
    pending: dict[Future[PageBatchResult], int] = {}
    ready: dict[int, PageBatchResult] = {}
    next_submit = 0
    next_write = 0
    failure_batch: int | None = None

    try:
        while next_write < len(page_batches):
            next_submit = _submit_available_batches(
                executor,
                page_batches,
                pending,
                ready,
                next_submit,
                failure_batch,
                max_in_flight,
            )

            batch = ready.pop(next_write, None)
            if batch is not None:
                yield from batch.pages
                _validate_completed_batch(batch, page_batches[next_write])
                next_write += 1
                continue

            if not pending:
                raise RuntimeError("OCR worker did not return the next page batch")

            failure_batch = _collect_completed_batches(
                pending, ready, token_usage_collector, failure_batch
            )
    finally:
        for future in pending:
            future.cancel()
        executor.shutdown(wait=True, cancel_futures=True)


def _submit_available_batches(
    executor: ProcessPoolExecutor,
    page_batches: list[list[int]],
    pending: dict[Future[PageBatchResult], int],
    ready: dict[int, PageBatchResult],
    next_submit: int,
    failure_batch: int | None,
    max_in_flight: int,
) -> int:
    while (
        failure_batch is None
        and next_submit < len(page_batches)
        and len(pending) + len(ready) < max_in_flight
    ):
        batch_index = next_submit
        pending[executor.submit(_extract_batch, page_batches[batch_index])] = batch_index
        next_submit += 1
    return next_submit


def _validate_completed_batch(
    batch: PageBatchResult,
    expected_page_indices: list[int],
) -> None:
    if batch.error is not None:
        raise batch.error
    if len(batch.pages) != len(expected_page_indices):
        raise RuntimeError("OCR worker returned an incomplete page batch")


def _collect_completed_batches(
    pending: dict[Future[PageBatchResult], int],
    ready: dict[int, PageBatchResult],
    token_usage_collector: TokenUsageCollector | None,
    failure_batch: int | None,
) -> int | None:
    completed, _ = wait(pending, return_when=FIRST_COMPLETED)
    for future in completed:
        batch_index = pending.pop(future)
        try:
            result = future.result()
        except (
            APIError,
            AssertionError,
            CancelledError,
            ImportError,
            IndexError,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
            pymupdf.mupdf.FzErrorBase,
        ) as error:
            result = PageBatchResult([], empty_token_usage(), error)
        if token_usage_collector is not None:
            token_usage_collector.add(result.token_usage)
        ready[batch_index] = result
        if result.error is not None:
            failure_batch = (
                batch_index
                if failure_batch is None
                else min(failure_batch, batch_index)
            )
    return failure_batch
