import logging

import pymupdf

from ...model.ocr_config import OCRConfig
from ...model.ocr_result import OcrResult
from ...utils.metadata import extract_text_metadata
from .py_mu_pdf_page_provider import PyMuPDFPageProvider

logger = logging.getLogger(__name__)


class PyMuPDFProvider(PyMuPDFPageProvider):
    @property
    def name(self) -> str:
        return "pymupdf"

    def extract_page(
        self,
        page: pymupdf.Page,
        ocr_config: OCRConfig,
    ) -> OcrResult:
        native_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
        native_text = page.get_text(textpage=native_page)
        text, text_page, attempted = self._extract_page_text(
            page,
            native_text,
            page.number + 1,
            ocr_config,
        )
        return OcrResult(
            page_number=page.number + 1,
            text=text,
            metadata=extract_text_metadata(
                self._extract_text_spans(
                    page, text_page if text_page is not None else native_page
                )
            ),
            ocr_attempted=attempted,
            native_fallback=attempted and text_page is None,
        )

    @staticmethod
    def _is_ocr_text_improvement(native_text: str, ocr_text: str) -> bool:
        return len(ocr_text.strip()) > len(native_text.strip())

    def _extract_page_text(
        self,
        page: pymupdf.Page,
        native_text: str,
        page_number: int,
        ocr_config: OCRConfig,
    ) -> tuple[str, pymupdf.TextPage | None, bool]:
        ocr_reason = self._get_ocr_reason(page, native_text, ocr_config)
        if ocr_reason is None:
            return native_text, None, False

        logger.info(
            "OCR detection applied on page %s: %s",
            page_number,
            ocr_reason,
        )
        try:
            ocr_text_page = page.get_textpage_ocr(
                language=ocr_config.ocr_language.ocr_code,
                dpi=ocr_config.ocr_dpi.value,
                full=True,
            )
            ocr_text = page.get_text(textpage=ocr_text_page)
        except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
            logger.warning(
                "OCR failed on page %s; retaining native text: "
                "reason=%s native_text_length=%s error_type=%s",
                page_number,
                ocr_reason,
                len(native_text.strip()),
                type(error).__name__,
            )
            return native_text, None, True

        logger.warning(
            "The page %s was not identified properly, attempting OCR improvement",
            page_number,
        )
        if self._is_ocr_text_improvement(native_text, ocr_text):
            logger.info(
                "OCR text selected on page %s: reason=%s "
                "native_text_length=%s ocr_text_length=%s",
                page_number,
                ocr_reason,
                len(native_text.strip()),
                len(ocr_text.strip()),
            )
            return ocr_text, ocr_text_page, True

        logger.info(
            "OCR text rejected on page %s; retaining native text: "
            "reason=%s native_text_length=%s ocr_text_length=%s",
            page_number,
            ocr_reason,
            len(native_text.strip()),
            len(ocr_text.strip()),
        )
        return native_text, None, True
