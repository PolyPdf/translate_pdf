from collections.abc import Callable
from importlib import import_module
from typing import Protocol, cast

import numpy as np
import pymupdf
from numpy.typing import NDArray

from .paddleocr_engine import PaddleOCRResult, full_ocr


class _OCRModule(Protocol):
    def exec_ocr_full(
        self,
        page: pymupdf.Page,
        full_ocr: Callable[[NDArray[np.uint8]], list[PaddleOCRResult]],
        *,
        dpi: int,
        language: str | None,
        keep_ocr_text: bool,
    ) -> None: ...


def exec_ocr(
    page: pymupdf.Page,
    *,
    dpi: int,
    language: str,
    keep_ocr_text: bool,
) -> None:
    def run(image: NDArray[np.uint8]) -> list[PaddleOCRResult]:
        return full_ocr(image, language)

    ocr_module = cast(
        _OCRModule,
        import_module("pymupdf4llm.ocr.exec_ocr_interface"),
    )
    ocr_module.exec_ocr_full(
        page,
        run,
        dpi=dpi,
        language=language,
        keep_ocr_text=keep_ocr_text,
    )
