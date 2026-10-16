import json
import logging
from collections.abc import Generator
from importlib import import_module
from pathlib import Path
from typing import cast

import pymupdf

from ..utils.layout_metadata import parse_layout_result
from ..utils.metadata import extract_text_metadata
from ..utils.pdf_runtime import pdf_runtime
from .layout_api import LayoutAPI, OCRFunction, TesseractAPI
from .metadata import TextMetadata, TextSpan
from .ocr_config import OCRConfig
from .ocr_language import OCRLanguage
from .ocr_provider import OcrProvider
from .ocr_result import OcrResult
from .py_mu_pdf_text import PyMuPDFTextPageData

logger = logging.getLogger(__name__)


class PyMuPDF4LLMProvider(OcrProvider):
    @property
    def name(self) -> str:
        return "pymupdf4llm"

    def __init__(self) -> None:
        self._api: LayoutAPI | None = None

    def extract_pages(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
    ) -> Generator[OcrResult]:
        with pdf_runtime(), pymupdf.open(input_path) as doc:
            for page_index in range(doc.page_count):
                logger.info(
                    "PDF text extraction started page: %s provider: %s",
                    page_index + 1,
                    self.name,
                )
                yield self.extract_page(doc.load_page(page_index), ocr_config)

    def extract_page(
        self,
        page: pymupdf.Page,
        ocr_config: OCRConfig,
    ) -> OcrResult:
        page_number = page.number + 1
        native_text = page.get_text()
        native_metadata = extract_text_metadata(self._extract_native_text_spans(page))
        ocr_attempted = False
        configured_dpi = ocr_config.ocr_dpi.value
        configured_language = ocr_config.ocr_language

        def observed_ocr(
            page: pymupdf.Page,
            dpi: int,
            language: str,
            keep_ocr_text: bool,
        ) -> None:
            nonlocal ocr_attempted
            ocr_attempted = True
            self._run_configured_ocr(
                page,
                dpi=configured_dpi,
                language=configured_language,
                keep_ocr_text=keep_ocr_text,
            )

        api: LayoutAPI | None = None
        try:
            api = self._get_layout_api()
            api.use_layout(True)
            raw = self._to_layout_json(
                api,
                page,
                configured_language,
                configured_dpi,
                observed_ocr,
            )
            result = parse_layout_result(json.loads(raw), page_number, ocr_attempted)
            if not result.text.strip() and native_text.strip():
                raise ValueError("Layout returned no text for a native text page")
            return result
        except (
            AssertionError,
            ImportError,
            IndexError,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
            pymupdf.mupdf.FzErrorBase,
        ) as error:
            return self._retain_native_text(
                page_number,
                native_text,
                native_metadata,
                ocr_attempted,
                error,
            )
        finally:
            if api is not None:
                api.use_layout(False)

    def _get_layout_api(self) -> LayoutAPI:
        if self._api is None:
            self._api = cast(LayoutAPI, import_module("pymupdf4llm"))
        return self._api

    @staticmethod
    def _run_configured_ocr(
        page: pymupdf.Page,
        *,
        dpi: int,
        language: OCRLanguage,
        keep_ocr_text: bool,
    ) -> None:
        tessdata = pymupdf.get_tessdata()
        if not tessdata or not (
            Path(tessdata) / f"{language.value}.traineddata"
        ).is_file():
            raise RuntimeError("Configured Tesseract language data is unavailable")

        tesseract = cast(TesseractAPI, import_module("pymupdf4llm.ocr.tesseract_api"))
        # PyMuPDF4LLM 1.28.2's JSON wrapper doesn't forward ocr_dpi.
        # Pass our configured DPI directly to its official OCR adapter.
        tesseract.exec_ocr(
            page,
            dpi=dpi,
            language=language.value,
            keep_ocr_text=keep_ocr_text,
        )

    @staticmethod
    def _to_layout_json(
        api: LayoutAPI,
        page: pymupdf.Page,
        language: OCRLanguage,
        dpi: int,
        ocr_function: OCRFunction,
    ) -> str:
        doc = page.parent
        if doc is None:
            raise ValueError("Cannot extract an orphan page")
        return api.to_json(
            doc,
            pages=[page.number],
            use_ocr=True,
            force_ocr=False,
            ocr_language=language.value,
            ocr_dpi=dpi,
            ocr_function=ocr_function,
            force_text=True,
            write_images=False,
            embed_images=False,
            show_progress=False,
        )

    def _retain_native_text(
        self,
        page_number: int,
        native_text: str,
        native_metadata: list[TextMetadata],
        ocr_attempted: bool,
        error: Exception,
    ) -> OcrResult:
        logger.warning(
            "PDF provider failed page: %s provider: %s error_type: %s "
            "native_characters: %s ocr_attempted: %s native_fallback: %s",
            page_number,
            self.name,
            type(error).__name__,
            sum(not character.isspace() for character in native_text),
            ocr_attempted,
            True,
        )
        return OcrResult(
            page_number=page_number,
            text=native_text,
            metadata=native_metadata,
            ocr_attempted=ocr_attempted,
            native_fallback=True,
        )

    @staticmethod
    def _extract_native_text_spans(page: pymupdf.Page) -> list[TextSpan]:
        page_data = cast(PyMuPDFTextPageData, page.get_text("dict"))
        return [
            span
            for block in page_data.get("blocks", [])
            for line in block.get("lines", [])
            for span in line.get("spans", [])
        ]
