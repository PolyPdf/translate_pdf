import json
import logging
from importlib import import_module
from pathlib import Path
from typing import cast

import pymupdf

from ....shared.language.model.language import Language
from ...model.metadata import TextMetadata
from ...model.ocr_config import OCRConfig
from ...model.ocr_result import OcrResult
from ...utils.layout_metadata import parse_layout_result
from ...utils.metadata import extract_text_metadata
from ..pymupdf.py_mu_pdf_page_provider import PyMuPDFPageProvider
from .layout_api import OCRAPI, LayoutAPI, OCRFunction

logger = logging.getLogger(__name__)


class PyMuPDF4LLMProvider(PyMuPDFPageProvider):
    @property
    def name(self) -> str:
        return "pymupdf4llm"

    @property
    def _ocr_module_name(self) -> str:
        return "pymupdf4llm.ocr.tesseract_api"

    @property
    def _requires_tesseract(self) -> bool:
        return True

    def __init__(self) -> None:
        super().__init__()
        self._api: LayoutAPI | None = None

    def extract_page(
        self,
        page: pymupdf.Page,
        ocr_config: OCRConfig,
    ) -> OcrResult:
        page_number = page.number + 1
        native_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
        native_text = page.get_text(textpage=native_page)
        ocr_attempted = False
        configured_dpi = ocr_config.ocr_dpi.value
        configured_language = ocr_config.ocr_language
        ocr_reason = self._get_ocr_reason(page, native_text, ocr_config)
        force_ocr = ocr_reason is not None

        if ocr_reason is not None:
            logger.info(
                "OCR detection applied on page %s: %s",
                page_number,
                ocr_reason,
            )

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
                force_ocr=force_ocr,
            )
            result = parse_layout_result(
                json.loads(raw),
                page_number,
                ocr_attempted,
                # Scans and artwork keep their lines: each may be a separate label.
                paragraphs=not ocr_attempted and not page.get_images(full=True),
            )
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
                extract_text_metadata(self._extract_text_spans(page, native_page)),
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

    def _run_configured_ocr(
        self,
        page: pymupdf.Page,
        *,
        dpi: int,
        language: Language,
        keep_ocr_text: bool,
    ) -> None:
        if self._requires_tesseract:
            tessdata = pymupdf.get_tessdata()
            if not tessdata or not (
                Path(tessdata) / f"{language.ocr_code}.traineddata"
            ).is_file():
                raise RuntimeError(
                    "Configured Tesseract language data is unavailable"
                )

        ocr_api = cast(OCRAPI, import_module(self._ocr_module_name))
        # PyMuPDF4LLM 1.28.2's JSON wrapper doesn't reliably forward ocr_dpi.
        # Pass our configured values directly to its official OCR adapter.
        ocr_api.exec_ocr(
            page,
            dpi=dpi,
            language=language.ocr_code,
            keep_ocr_text=keep_ocr_text,
        )

    @staticmethod
    def _to_layout_json(
        api: LayoutAPI,
        page: pymupdf.Page,
        language: Language,
        dpi: int,
        ocr_function: OCRFunction,
        *,
        force_ocr: bool,
    ) -> str:
        doc = page.parent
        if doc is None:
            raise ValueError("Cannot extract an orphan page")
        return api.to_json(
            doc,
            pages=[page.number],
            use_ocr=True,
            force_ocr=force_ocr,
            ocr_language=language.ocr_code,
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
