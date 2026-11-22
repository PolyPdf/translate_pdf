from collections.abc import Callable, Generator, Sequence
from pathlib import Path

import psycopg2
import pytest

from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.ocr2pdf.model.metadata import (
    BoundingBox,
    Ocr2PdfMetadata,
    TextMetadata,
)
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_result import OcrResult
from translate_pdf.ocr2pdf.model.page_batch_result import TimedPageResult
from translate_pdf.ocr2pdf.providers.ocr_provider import OcrProvider
from translate_pdf.ocr2pdf.providers.page_range_ocr_worker import PageRangeOcrWorker
from translate_pdf.ocr2pdf.utils import pdf_text_extraction as extraction
from translate_pdf.shared.database.model.cached_page import CachedPage
from translate_pdf.shared.model.page_extraction_method import PageExtractionMethod


class FakeOcrProvider(OcrProvider):
    def __init__(
        self,
        results: Sequence[OcrResult] = (),
        page_count: int | None = 2,
        *,
        worker_factory: Callable[[], PageRangeOcrWorker] | None = None,
        extraction_error: Exception | None = None,
    ) -> None:
        self.results = list(results)
        self.page_count = page_count
        self.worker_factory = worker_factory
        self.extraction_error = extraction_error

    @property
    def name(self) -> str:
        return "fake"

    def extract_pages(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int] | None = None,
    ) -> Generator[OcrResult]:
        yield from self.results
        if self.extraction_error is not None:
            raise self.extraction_error

    def get_page_count(self, input_path: Path) -> int | None:
        return self.page_count

    def parallel_worker_factory(self) -> Callable[[], PageRangeOcrWorker] | None:
        return self.worker_factory


class FakeWorker:
    def open_page_source(self, input_path: Path, ocr_config: OCRConfig) -> None:
        pass

    def extract_page_index(self, page_index: int) -> OcrResult:
        return _result(page_index + 1, "worker")


def _result(page: int, text: str, *, ocr: bool = False, fallback: bool = False) -> OcrResult:
    metadata = TextMetadata(text, None, "10", BoundingBox(0, 0, 1, 1))
    return OcrResult(page, text, [metadata], ocr, fallback)


def _cached_page(page: int, text: str, method: PageExtractionMethod) -> CachedPage:
    return CachedPage(
        text,
        b"digest",
        method,
        extraction.PageMetadata(page, []),
    )


def _metadata() -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        run_id=5,
        document_id=9,
        ocr_provider="fake",
        duration_seconds=0.1,
        success=True,
        needed_ocr=False,
        status="OK",
        error_list=[],
        artifacts=[],
        token_usage={
            "promptTokens": 0,
            "completionTokens": 0,
            "totalTokens": 0,
            "calls": 0,
            "reportedCalls": 0,
        },
        data=[],
    )


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeOcrProvider,
    *,
    cached: dict[int, CachedPage] | None = None,
    no_cache: bool = False,
    write_artifacts: bool = False,
    max_workers: int = 1,
) -> Ocr2PdfMetadata:
    monkeypatch.setattr(extraction, "load_cached_pages", lambda *_: cached or {})
    monkeypatch.setattr(extraction, "begin_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "save_page_extraction", lambda *_: None)
    monkeypatch.setattr(extraction, "fail_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "write_step_reports", lambda *args, **kwargs: _metadata())
    return extraction.process_pdf_text_extraction(
        tmp_path / "input.pdf",
        tmp_path / "output.txt",
        5,
        OCRConfig(max_workers=max_workers),
        provider,
        document_id=9,
        extraction_config_sha256=b"config",
        input_artifact_path=tmp_path / "input.pdf",
        no_cache=no_cache,
        write_artifacts=write_artifacts,
    )


def test_extracts_missing_pages_and_reuses_valid_cached_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cached = {
        1: _cached_page(1, "cached", PageExtractionMethod.OCR),
        8: _cached_page(8, "outside", PageExtractionMethod.NATIVE),
    }
    provider = FakeOcrProvider([_result(2, "native"), _result(3, "ocr", ocr=True)], 3)

    metadata = _run(tmp_path, monkeypatch, provider, cached=cached)

    assert metadata.success


def test_all_pages_can_be_reused_without_ocr_and_exported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cached = {
        1: _cached_page(1, "cached one", PageExtractionMethod.NATIVE),
        2: _cached_page(2, "cached two", PageExtractionMethod.NATIVE),
    }
    provider = FakeOcrProvider([], 2)

    metadata = _run(
        tmp_path,
        monkeypatch,
        provider,
        cached=cached,
        write_artifacts=True,
    )

    assert metadata.success
    assert not metadata.needed_ocr
    assert (tmp_path / "output.txt").is_file()


def test_extracts_with_parallel_provider_and_fallback_page_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FakeOcrProvider([], None, worker_factory=FakeWorker)
    monkeypatch.setattr(extraction, "get_pdf_page_count", lambda _: 2)
    monkeypatch.setattr(
        extraction,
        "extract_parallel_pages",
        lambda *args, **kwargs: iter(
            [
                TimedPageResult(_result(1, "fallback", fallback=True), 0.01),
                TimedPageResult(_result(2, "ocr", ocr=True), 0.02),
            ]
        ),
    )
    monkeypatch.setattr(extraction, "get_page_batch_size", lambda *_: 1)

    assert _run(tmp_path, monkeypatch, provider, max_workers=2).success


def test_no_cache_skips_database_read_and_can_skip_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        extraction,
        "load_cached_pages",
        lambda *_: pytest.fail("cache lookup should be skipped"),
    )
    monkeypatch.setattr(extraction, "get_pdf_page_count", lambda _: 1)
    monkeypatch.setattr(extraction, "begin_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "save_page_extraction", lambda *_: None)
    monkeypatch.setattr(extraction, "fail_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "write_step_reports", lambda *args, **kwargs: _metadata())
    provider = FakeOcrProvider([_result(1, "native")], 1)

    assert extraction.process_pdf_text_extraction(
        tmp_path / "input.pdf",
        tmp_path / "output.txt",
        5,
        OCRConfig(max_workers=4),
        provider,
        document_id=9,
        extraction_config_sha256=b"config",
        input_artifact_path=tmp_path / "input.pdf",
        no_cache=True,
        write_artifacts=False,
    ).success
    assert not (tmp_path / "output.txt").exists()


@pytest.mark.parametrize(
    ("error", "expected_detail"),
    [
        (LlmOcrResponseError("invalid OCR response"), "invalid OCR response"),
        (ValueError("invalid page"), "ValueError"),
    ],
)
def test_records_failure_details_and_reraises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_detail: str,
) -> None:
    provider = FakeOcrProvider([_result(1, "partial")], 2, extraction_error=error)
    monkeypatch.setattr(extraction, "load_cached_pages", lambda *_: {})
    monkeypatch.setattr(extraction, "begin_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "save_page_extraction", lambda *_: None)
    monkeypatch.setattr(extraction, "fail_page_extractions", lambda *_: None)
    reports: list[dict[str, object]] = []
    monkeypatch.setattr(
        extraction,
        "write_step_reports",
        lambda *args, **kwargs: reports.append(kwargs) or _metadata(),
    )
    with pytest.raises(type(error)):
        extraction.process_pdf_text_extraction(
            tmp_path / "input.pdf",
            tmp_path / "output.txt",
            5,
            OCRConfig(max_workers=1),
            provider,
            document_id=9,
            extraction_config_sha256=b"config",
            input_artifact_path=tmp_path / "input.pdf",
            write_artifacts=True,
        )

    assert reports[0]["error_list"] == [expected_detail]
    assert (tmp_path / "output.txt").is_file()


def test_database_failure_recording_error_is_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FakeOcrProvider([], 1)
    monkeypatch.setattr(extraction, "load_cached_pages", lambda *_: {})
    monkeypatch.setattr(extraction, "begin_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "save_page_extraction", lambda *_: None)
    monkeypatch.setattr(extraction, "fail_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "fail_page_extractions", lambda *_: (_ for _ in ()).throw(psycopg2.Error()))
    monkeypatch.setattr(extraction, "write_step_reports", lambda *args, **kwargs: _metadata())

    with pytest.raises(RuntimeError, match="did not produce all"):
        extraction.process_pdf_text_extraction(
            tmp_path / "input.pdf",
            tmp_path / "output.txt",
            5,
            OCRConfig(max_workers=1),
            provider,
            document_id=9,
            extraction_config_sha256=b"config",
            input_artifact_path=tmp_path / "input.pdf",
            write_artifacts=False,
        )


def test_unexpected_page_number_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FakeOcrProvider([_result(1, "expected"), _result(1, "repeated")], 1)
    monkeypatch.setattr(extraction, "load_cached_pages", lambda *_: {})
    monkeypatch.setattr(extraction, "begin_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "save_page_extraction", lambda *_: None)
    monkeypatch.setattr(extraction, "fail_page_extractions", lambda *_: None)
    monkeypatch.setattr(extraction, "write_step_reports", lambda *args, **kwargs: _metadata())

    with pytest.raises(ValueError, match="unexpected or repeated"):
        extraction.process_pdf_text_extraction(
            tmp_path / "input.pdf",
            tmp_path / "output.txt",
            5,
            OCRConfig(max_workers=1),
            provider,
            document_id=9,
            extraction_config_sha256=b"config",
            input_artifact_path=tmp_path / "input.pdf",
            write_artifacts=False,
        )


def test_extract_serial_pages_returns_early_for_empty_request() -> None:
    assert list(extraction._extract_serial_pages(Path("unused"), OCRConfig(), FakeOcrProvider(), [])) == []


def test_parallel_extraction_requires_more_than_one_missing_page_and_worker(
) -> None:
    factory = FakeOcrProvider
    assert extraction._parallel_extraction_parameters(None, 3, 4) is None
    assert extraction._parallel_extraction_parameters(factory, 1, 4) is None
    assert extraction._parallel_extraction_parameters(factory, 2, 1) is None
    assert extraction._parallel_extraction_parameters(factory, 2, 2) is factory
