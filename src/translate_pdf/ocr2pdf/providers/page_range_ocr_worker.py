from pathlib import Path
from typing import Protocol

from ..model.ocr_config import OCRConfig
from ..model.ocr_result import OcrResult


class PageRangeOcrWorker(Protocol):
    def open_page_source(self, input_path: Path, ocr_config: OCRConfig) -> None: ...

    def extract_page_index(self, page_index: int) -> OcrResult: ...
