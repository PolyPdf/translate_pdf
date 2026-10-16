from typing import Protocol

import pymupdf


class OCRFunction(Protocol):
    def __call__(
        self,
        page: pymupdf.Page,
        dpi: int,
        language: str,
        keep_ocr_text: bool,
    ) -> None: ...


class LayoutAPI(Protocol):
    def use_layout(self, yes: bool) -> None: ...

    def to_json(
        self,
        doc: pymupdf.Document,
        *,
        pages: list[int],
        use_ocr: bool,
        force_ocr: bool,
        ocr_language: str,
        ocr_dpi: int,
        ocr_function: OCRFunction,
        force_text: bool,
        write_images: bool,
        embed_images: bool,
        show_progress: bool,
    ) -> str: ...


class TesseractAPI(Protocol):
    def exec_ocr(
        self,
        page: pymupdf.Page,
        *,
        dpi: int,
        language: str,
        keep_ocr_text: bool,
    ) -> None: ...
