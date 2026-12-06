from collections.abc import Sequence
from pathlib import Path
from typing import Self

import pytest

from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.model.ocr_result import OcrResult
from translate_pdf.ocr2pdf.providers.pymupdf import py_mu_pdf_page_provider
from translate_pdf.ocr2pdf.providers.pymupdf.py_mu_pdf_provider import PyMuPDFProvider
from translate_pdf.ocr2pdf.utils import pdf_runtime


class FakeRect:
    def __init__(self, width: float, height: float) -> None:
        self.width = width
        self.height = height


class FakePage:
    def __init__(
        self,
        *,
        number: int = 0,
        drawings: int = 0,
        images: Sequence[tuple[int, ...]] = (),
        image_rects: Sequence[FakeRect] = (),
    ) -> None:
        self.number = number
        self.rect = FakeRect(100, 100)
        self.drawings = drawings
        self.images = list(images)
        self.image_rects = list(image_rects)
        self.ocr_text = "OCR text long enough"
        self.ocr_error: Exception | None = None

    def get_cdrawings(self) -> list[object]:
        return [object() for _ in range(self.drawings)]

    def get_images(self, full: bool) -> list[tuple[int, ...]]:
        return list(self.images)

    def get_image_rects(self, image_number: int) -> list[FakeRect]:
        return list(self.image_rects)

    def get_textpage(self, *, flags: int) -> str:
        return "native-page"

    def get_textpage_ocr(self, *, language: str, dpi: int, full: bool) -> str:
        if self.ocr_error is not None:
            raise self.ocr_error
        return "ocr-page"

    def get_text(
        self, format: str = "text", *, textpage: str
    ) -> str | dict[str, list[object]]:
        if format == "dict":
            return {
                "blocks": [
                    {"lines": [{"spans": [{"text": "a"}]}, {"spans": [{"text": "b"}]}]},
                    {"lines": [{"spans": [{"text": "c"}]}]},
                    {},
                ]
            }
        return self.ocr_text if textpage == "ocr-page" else "native"


class FakeDocument:
    def __init__(self, pages: Sequence[FakePage]) -> None:
        self.pages = list(pages)
        self.page_count = len(pages)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def load_page(self, index: int) -> FakePage:
        return self.pages[index]


def test_ocr_detection_decides_from_drawings_text_and_image_coverage() -> None:
    config = OCRConfig(
        minimum_drawing_count_for_ocr=3,
        minimum_extracted_text_length=4,
        minimum_image_coverage_for_ocr=0.5,
    )

    assert "drawing_count" in PyMuPDFProvider._get_ocr_reason(FakePage(drawings=3), "", config)
    assert PyMuPDFProvider._get_ocr_reason(FakePage(), "native", config) is None
    assert PyMuPDFProvider._get_ocr_reason(FakePage(), "abc", config) is None
    assert PyMuPDFProvider._get_ocr_reason(
        FakePage(images=[(1,)]), "", config
    ) == "native_text_length=0; image_count=1"
    assert "max_image_coverage=0.640" in PyMuPDFProvider._get_ocr_reason(
        FakePage(images=[(1,)], image_rects=[FakeRect(80, 80)]), "abc", config
    )
    assert PyMuPDFProvider._get_ocr_reason(
        FakePage(images=[(1,)], image_rects=[FakeRect(20, 20)]), "abc", config
    ) is None
    assert PyMuPDFProvider._get_ocr_reason(
        FakePage(images=[(1,)], image_rects=[]), "abc", config
    ) is None


def test_native_text_path_and_ocr_selection_outcomes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = PyMuPDFProvider()
    monkeypatch.setattr(provider, "_get_ocr_reason", lambda *args: None)
    monkeypatch.setattr(provider, "_extract_text_spans", lambda *args: [])
    page = FakePage(number=4)

    native = provider.extract_page(page, OCRConfig())
    assert native.page_number == 5
    assert native.text == "native"
    assert not native.ocr_attempted
    assert not native.native_fallback

    monkeypatch.setattr(provider, "_get_ocr_reason", lambda *args: "needs OCR")
    better = provider.extract_page(page, OCRConfig())
    assert better.text == page.ocr_text
    assert better.ocr_attempted

    page.ocr_text = "x"
    rejected = provider.extract_page(page, OCRConfig())
    assert rejected.text == "native"
    assert rejected.ocr_attempted
    assert rejected.native_fallback

    page.ocr_error = RuntimeError("OCR unavailable")
    failed = provider.extract_page(page, OCRConfig())
    assert failed.text == "native"
    assert failed.ocr_attempted
    assert failed.native_fallback

    assert provider._is_ocr_text_improvement(" native ", "better OCR")
    assert not provider._is_ocr_text_improvement("same", " same ")


def test_page_provider_page_count_iteration_and_selected_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [FakePage(number=index) for index in range(3)]
    document = FakeDocument(pages)
    monkeypatch.setattr(py_mu_pdf_page_provider.pymupdf, "open", lambda _: document)
    monkeypatch.setattr(pdf_runtime.pymupdf, "set_messages", lambda **_: None)
    provider = PyMuPDFProvider()
    monkeypatch.setattr(provider, "extract_page", lambda page, _: OcrResult(page.number + 1, str(page.number), [], False))

    assert provider.name == "pymupdf"
    assert provider.get_page_count(Path("input.pdf")) == 3
    assert provider.parallel_worker_factory() is PyMuPDFProvider
    assert [result.page_number for result in provider.extract_pages(Path("input.pdf"), OCRConfig())] == [1, 2, 3]
    assert [result.page_number for result in provider.extract_pages_for_numbers(Path("input.pdf"), OCRConfig(), [3, 1])] == [3, 1]
    invalid_pages = provider.extract_pages(Path("input.pdf"), OCRConfig(), [0])
    with pytest.raises(ValueError, match="outside the PDF"):
        list(invalid_pages)
    provider.open_page_source(Path("input.pdf"), OCRConfig())
    assert provider.extract_page_index(1).page_number == 2


def test_page_source_must_be_initialized_and_span_extraction_flattens_blocks() -> None:
    provider = PyMuPDFProvider()
    page_config = OCRConfig()
    with pytest.raises(RuntimeError, match="not initialized"):
        provider.extract_page_index(0)

    page = FakePage()
    assert [span["text"] for span in provider._extract_text_spans(page, "native-page")] == [
        "a",
        "b",
        "c",
    ]
    with pytest.raises(NotImplementedError, match="must implement extract_page"):
        py_mu_pdf_page_provider.PyMuPDFPageProvider.extract_page(
            provider, page, page_config
        )
