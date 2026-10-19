from abc import ABC, abstractmethod
from collections.abc import Generator
from pathlib import Path

from ..model.ocr_config import OCRConfig
from ..model.ocr_result import OcrResult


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
