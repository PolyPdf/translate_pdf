from abc import abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import override

import pymupdf

from ...model.ocr_config import OCRConfig
from ...model.ocr_result import OcrResult
from ...utils.pdf_runtime import pdf_runtime
from ..ocr_provider import OcrProvider
from ..page_range_ocr_worker import PageRangeOcrWorker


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

    @abstractmethod
    def extract_page(self, page: pymupdf.Page, ocr_config: OCRConfig) -> OcrResult:
        raise NotImplementedError("PyMuPDF providers must implement extract_page")
