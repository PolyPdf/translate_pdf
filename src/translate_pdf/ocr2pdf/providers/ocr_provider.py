from abc import ABC, abstractmethod
from collections.abc import Callable, Generator
from pathlib import Path

from ..model.ocr_config import OCRConfig
from ..model.ocr_result import OcrResult
from .page_range_ocr_worker import PageRangeOcrWorker


class OcrProvider(ABC):
    """Engine-independent contract implemented by each OCR provider."""

    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError("OCR providers must implement name")

    @abstractmethod
    def extract_pages(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
    ) -> Generator[OcrResult]:
        raise NotImplementedError("OCR providers must implement extract_pages")

    def get_page_count(self, input_path: Path) -> int | None:
        return None

    def parallel_worker_factory(
        self,
    ) -> Callable[[], PageRangeOcrWorker] | None:
        return None
