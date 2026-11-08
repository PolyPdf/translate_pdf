from abc import ABC, abstractmethod
from collections.abc import Callable, Generator, Sequence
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
        page_numbers: Sequence[int] | None = None,
    ) -> Generator[OcrResult]:
        raise NotImplementedError("OCR providers must implement extract_pages")

    def extract_pages_for_numbers(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int],
    ) -> Generator[OcrResult]:
        requested_pages = set(page_numbers)
        for result in self.extract_pages(input_path, ocr_config):
            if result.page_number in requested_pages:
                yield result

    def get_page_count(self, input_path: Path) -> int | None:
        return None

    def parallel_worker_factory(
        self,
    ) -> Callable[[], PageRangeOcrWorker] | None:
        return None
