from collections.abc import Callable
from importlib import import_module
from typing import Protocol, cast

import numpy as np
import pymupdf
from numpy.typing import NDArray

from ..paddleocr.paddleocr_engine import PaddleBox, detection_only


class _OCRModule(Protocol):
    def exec_ocr_detection(
        self,
        page: pymupdf.Page,
        detection_only: Callable[[NDArray[np.uint8]], list[tuple[PaddleBox, float]]],
        *,
        dpi: int,
        language: str,
        keep_ocr_text: bool,
    ) -> None: ...


def exec_ocr(
    page: pymupdf.Page,
    *,
    dpi: int,
    language: str,
    keep_ocr_text: bool,
) -> None:
    def run(image: NDArray[np.uint8]) -> list[tuple[PaddleBox, float]]:
        return detection_only(image, language)

    ocr_module = cast(
        _OCRModule,
        cast(object, import_module("pymupdf4llm.ocr.exec_ocr_interface")),
    )
    ocr_module.exec_ocr_detection(
        page,
        run,
        dpi=dpi,
        language=language,
        keep_ocr_text=keep_ocr_text,
    )
