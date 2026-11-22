from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path

import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, TextMetadata
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_result import OcrResult
from translate_pdf.ocr2pdf.model.page_batch_result import (
    PageBatchResult,
    TimedPageResult,
)
from translate_pdf.ocr2pdf.utils import parallel_extraction as parallel
from translate_pdf.shared.litellm.utils.token_usage import (
    TokenUsageCollector,
    empty_token_usage,
)


class FakeWorker:
    def __init__(
        self,
        results: dict[int, OcrResult] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.results = results or {}
        self.error = error
        self.opened: tuple[Path, OCRConfig] | None = None

    def open_page_source(self, input_path: Path, ocr_config: OCRConfig) -> None:
        self.opened = (input_path, ocr_config)

    def extract_page_index(self, page_index: int) -> OcrResult:
        if self.error is not None:
            raise self.error
        return self.results.get(page_index, _result(page_index + 1))


class FakeExecutor:
    def __init__(self, outcomes: dict[int, PageBatchResult | Exception | None]) -> None:
        self.outcomes = outcomes
        self.futures: dict[Future[PageBatchResult], int] = {}
        self.futures_by_batch: dict[int, Future[PageBatchResult]] = {}
        self.shutdown_called = False

    def submit(self, function: Callable[[list[int]], PageBatchResult], indices: list[int]) -> Future[PageBatchResult]:
        future: Future[PageBatchResult] = Future()
        batch_index = indices[0]
        outcome = self.outcomes[batch_index]
        if outcome is None:
            pass
        elif isinstance(outcome, Exception):
            future.set_exception(outcome)
        else:
            future.set_result(outcome)
        self.futures[future] = batch_index
        self.futures_by_batch[batch_index] = future
        return future

    def shutdown(self, *, wait: bool, cancel_futures: bool) -> None:
        self.shutdown_called = True


def _result(page_number: int) -> OcrResult:
    span = TextMetadata("text", None, "10", BoundingBox(0, 0, 1, 1))
    return OcrResult(page_number, "text", [span], False)


def _batch(*page_numbers: int, error: Exception | None = None) -> PageBatchResult:
    return PageBatchResult(
        [TimedPageResult(_result(number), 0.01) for number in page_numbers],
        empty_token_usage(),
        error,
    )


def test_batch_size_and_worker_initialization(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = FakeWorker()
    monkeypatch.setattr(parallel, "configure_logging", lambda _: None)

    assert parallel.get_page_batch_size(10, 3) == min(parallel.PAGE_BATCH_SIZE, 3)
    parallel._initialize_worker(Path("input.pdf"), lambda: worker, OCRConfig(), None)
    assert worker.opened == (Path("input.pdf"), OCRConfig())


def test_extract_batch_success_and_provider_errors() -> None:
    monkeypatch = pytest.MonkeyPatch()
    worker = FakeWorker()
    monkeypatch.setattr(parallel, "_worker_provider", worker)
    try:
        result = parallel._extract_batch([0, 1])
        assert [item.result.page_number for item in result.pages] == [1, 2]

        monkeypatch.setattr(
            parallel,
            "_worker_provider",
            FakeWorker({0: _result(3)}),
        )
        mismatch = parallel._extract_batch([0])
        assert isinstance(mismatch.error, ValueError)

        monkeypatch.setattr(
            parallel,
            "_worker_provider",
            FakeWorker({0: _result(1)}),
        )
        monkeypatch.setattr(
            parallel,
            "_worker_provider",
            FakeWorker(error=RuntimeError("worker failure")),
        )
        assert isinstance(parallel._extract_batch([0]).error, RuntimeError)
    finally:
        monkeypatch.undo()


def test_extract_batch_requires_initialized_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parallel, "_worker_provider", None)
    with pytest.raises(RuntimeError, match="not initialized"):
        parallel._extract_batch([0])


def test_parallel_batches_preserve_page_order_and_accumulate_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executor = FakeExecutor({
        0: _batch(1),
        1: _batch(2),
        2: _batch(3),
    })
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", lambda **_: executor)
    monkeypatch.setattr(parallel, "get_page_batch_size", lambda *_: 1)
    monkeypatch.setattr(
        parallel,
        "wait",
        lambda futures, return_when: (set(futures), set()),
    )
    usage = TokenUsageCollector()

    pages = list(
        parallel.extract_parallel_pages(
            Path("input.pdf"),
            [1, 2, 3],
            OCRConfig(max_workers=2),
            FakeWorker,
            token_usage_collector=usage,
        )
    )

    assert [page.result.page_number for page in pages] == [1, 2, 3]
    assert executor.shutdown_called
    assert usage.snapshot() == empty_token_usage()


def test_parallel_worker_failure_is_raised_after_prior_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker_error = RuntimeError("provider failed")
    executor = FakeExecutor({0: _batch(1), 1: _batch(error=worker_error)})
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", lambda **_: executor)
    monkeypatch.setattr(parallel, "get_page_batch_size", lambda *_: 1)
    monkeypatch.setattr(
        parallel,
        "wait",
        lambda futures, return_when: (set(futures), set()),
    )

    with pytest.raises(RuntimeError, match="provider failed"):
        list(
            parallel.extract_parallel_pages(
                Path("input.pdf"), [1, 2], OCRConfig(max_workers=1), FakeWorker
            )
        )
    assert executor.shutdown_called


def test_parallel_worker_future_exception_and_incomplete_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    crashed = FakeExecutor({0: RuntimeError("process crashed")})
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", lambda **_: crashed)
    monkeypatch.setattr(parallel, "get_page_batch_size", lambda *_: 1)
    monkeypatch.setattr(
        parallel,
        "wait",
        lambda futures, return_when: (set(futures), set()),
    )
    with pytest.raises(RuntimeError, match="process crashed"):
        list(parallel.extract_parallel_pages(Path("in"), [1], OCRConfig(), FakeWorker))

    incomplete = FakeExecutor({0: _batch()})
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", lambda **_: incomplete)
    with pytest.raises(RuntimeError, match="incomplete page batch"):
        list(parallel.extract_parallel_pages(Path("in"), [1], OCRConfig(), FakeWorker))


def test_parallel_extraction_rejects_missing_next_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executor = FakeExecutor({0: _batch(1)})
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", lambda **_: executor)
    monkeypatch.setattr(parallel, "get_page_batch_size", lambda *_: 1)

    def discard_pending(pending, return_when):
        pending.clear()
        return set(), set()

    monkeypatch.setattr(parallel, "wait", discard_pending)
    with pytest.raises(RuntimeError, match="did not return the next page batch"):
        list(parallel.extract_parallel_pages(Path("in"), [1], OCRConfig(), FakeWorker))


def test_closing_parallel_generator_cancels_in_flight_futures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executor = FakeExecutor({0: _batch(1), 1: None})
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", lambda **_: executor)
    monkeypatch.setattr(parallel, "get_page_batch_size", lambda *_: 1)
    monkeypatch.setattr(
        parallel,
        "wait",
        lambda futures, return_when: ({future for future in futures if future.done()}, set()),
    )
    pages = parallel.extract_parallel_pages(
        Path("in"), [1, 2], OCRConfig(max_workers=1), FakeWorker
    )

    assert next(pages).result.page_number == 1
    pages.close()

    assert executor.futures_by_batch[1].cancelled()
    assert executor.shutdown_called


def test_parallel_extraction_returns_for_empty_page_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        parallel,
        "ProcessPoolExecutor",
        lambda **_: pytest.fail("executor should not be created"),
    )
    assert list(parallel.extract_parallel_pages(Path("in"), [], OCRConfig(), FakeWorker)) == []
