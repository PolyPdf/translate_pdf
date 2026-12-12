import logging
from abc import abstractmethod
from collections.abc import Callable, Generator, Sequence
from pathlib import Path
from typing import cast, override

import pymupdf

from ...model.metadata import TextSpan
from ...model.ocr_config import OCRConfig
from ...model.ocr_result import OcrResult
from ...model.py_mu_pdf_text import PyMuPDFTextPageData
from ...utils.line_spans import merge_line_spans
from ...utils.pdf_runtime import pdf_runtime
from ..ocr_provider import OcrProvider
from ..page_range_ocr_worker import PageRangeOcrWorker

logger = logging.getLogger(__name__)


class PyMuPDFPageProvider(OcrProvider):
    def __init__(self) -> None:
        self._page_source: pymupdf.Document | None = None
        self._page_ocr_config: OCRConfig | None = None

    @override
    def get_page_count(self, input_path: Path) -> int:
        with pymupdf.open(input_path) as document:
            return document.page_count

    @override
    def parallel_worker_factory(self) -> Callable[[], PageRangeOcrWorker]:
        return type(self)

    def open_page_source(self, input_path: Path, ocr_config: OCRConfig) -> None:
        self._page_source = pymupdf.open(input_path)
        self._page_ocr_config = ocr_config

    def extract_page_index(self, page_index: int) -> OcrResult:
        page_source = self._page_source
        ocr_config = self._page_ocr_config
        if page_source is None or ocr_config is None:
            raise RuntimeError("PyMuPDF page source was not initialized")
        with pdf_runtime():
            return self.extract_page(page_source.load_page(page_index), ocr_config)

    @staticmethod
    def _get_ocr_reason(
        page: pymupdf.Page,
        text: str,
        ocr_config: OCRConfig,
    ) -> str | None:
        text_length = len(text.strip())
        drawing_count = len(page.get_cdrawings())
        if drawing_count >= ocr_config.minimum_drawing_count_for_ocr:
            return (
                f"native_text_length={text_length}; drawing_count={drawing_count} >= "
                f"minimum_drawing_count={ocr_config.minimum_drawing_count_for_ocr}"
            )

        if text_length and text_length >= ocr_config.minimum_extracted_text_length:
            return None

        images = page.get_images(full=True)
        if not images:
            return None
        if text_length == 0:
            return f"native_text_length=0; image_count={len(images)}"

        page_area = page.rect.width * page.rect.height
        max_image_coverage = float(
            max(
                (
                    image_rect.width * image_rect.height / page_area
                    for image in images
                    for image_rect in page.get_image_rects(image[0])
                ),
                default=0.0,
            )
        )
        if max_image_coverage >= ocr_config.minimum_image_coverage_for_ocr:
            return (
                f"native_text_length={text_length} < "
                f"minimum_text_length={ocr_config.minimum_extracted_text_length}; "
                f"max_image_coverage={max_image_coverage:.3f} >= "
                f"minimum_image_coverage={ocr_config.minimum_image_coverage_for_ocr}"
            )
        return None

    def extract_pages(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int] | None = None,
    ) -> Generator[OcrResult]:
        with pdf_runtime(), pymupdf.open(input_path) as doc:
            page_indices = (
                range(doc.page_count)
                if page_numbers is None
                else (page_number - 1 for page_number in page_numbers)
            )
            for page_index in page_indices:
                if not 0 <= page_index < doc.page_count:
                    raise ValueError("Requested OCR page is outside the PDF")
                logger.info(
                    "PDF text extraction started page: %s provider: %s",
                    page_index + 1,
                    self.name,
                )
                yield self.extract_page(doc.load_page(page_index), ocr_config)

    def extract_pages_for_numbers(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int],
    ) -> Generator[OcrResult]:
        yield from self.extract_pages(input_path, ocr_config, page_numbers)

    @staticmethod
    def _extract_text_spans(
        page: pymupdf.Page,
        text_page: pymupdf.TextPage,
    ) -> list[TextSpan]:
        page_data = cast(
            PyMuPDFTextPageData,
            page.get_text("dict", textpage=text_page),
        )
        return [
            span
            for block in page_data.get("blocks", [])
            for line in block.get("lines", [])
            for span in merge_line_spans(line.get("spans", []))
        ]

    @abstractmethod
    def extract_page(self, page: pymupdf.Page, ocr_config: OCRConfig) -> OcrResult:
        raise NotImplementedError("PyMuPDF providers must implement extract_page")
