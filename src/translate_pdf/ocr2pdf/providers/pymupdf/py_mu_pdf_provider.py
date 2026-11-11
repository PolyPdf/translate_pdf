import logging
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import cast

import pymupdf

from ...model.metadata import TextSpan
from ...model.ocr_config import OCRConfig
from ...model.ocr_result import OcrResult
from ...model.py_mu_pdf_text import PyMuPDFTextPageData
from ...utils.metadata import extract_text_metadata
from ...utils.pdf_runtime import pdf_runtime
from .py_mu_pdf_page_provider import PyMuPDFPageProvider

logger = logging.getLogger(__name__)


class PyMuPDFProvider(PyMuPDFPageProvider):
    @property
    def name(self) -> str:
        return "pymupdf"

    @staticmethod
    def _get_ocr_reason(
        page: pymupdf.Page,
        text: str,
        ocr_config: OCRConfig,
    ) -> str | None:
        text_length = len(text.strip())
        drawing_count = len(page.get_drawings())
        if drawing_count >= ocr_config.minimum_drawing_count_for_ocr:
            return (
                f"native_text_length={text_length}; drawing_count={drawing_count} >= "
                f"minimum_drawing_count={ocr_config.minimum_drawing_count_for_ocr}"
            )

        images = page.get_images(full=True)
        if not images:
            return None
        if text_length == 0:
            return f"native_text_length=0; image_count={len(images)}"

        if text_length >= ocr_config.minimum_extracted_text_length:
            return None

        page_area = page.rect.width * page.rect.height
        max_image_coverage = float(
            max(
                (
                    image_rect.width * image_rect.height / page_area
                    for image in images
                    for image_rect in page.get_image_rects(image[0])
                ),
                default=0.0,
            )
        )
        if max_image_coverage >= ocr_config.minimum_image_coverage_for_ocr:
            return (
                f"native_text_length={text_length} < "
                f"minimum_text_length={ocr_config.minimum_extracted_text_length}; "
                f"max_image_coverage={max_image_coverage:.3f} >= "
                f"minimum_image_coverage={ocr_config.minimum_image_coverage_for_ocr}"
            )
        return None

    def extract_pages(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int] | None = None,
    ) -> Generator[OcrResult]:
        with pdf_runtime(), pymupdf.open(input_path) as doc:
            page_indices = (
                range(doc.page_count)
                if page_numbers is None
                else (page_number - 1 for page_number in page_numbers)
            )
            for page_index in page_indices:
                if not 0 <= page_index < doc.page_count:
                    raise ValueError("Requested OCR page is outside the PDF")
                logger.info(
                    "PDF text extraction started page: %s provider: %s",
                    page_index + 1,
                    self.name,
                )
                yield self.extract_page(doc.load_page(page_index), ocr_config)

    def extract_pages_for_numbers(
        self,
        input_path: Path,
        ocr_config: OCRConfig,
        page_numbers: Sequence[int],
    ) -> Generator[OcrResult]:
        yield from self.extract_pages(input_path, ocr_config, page_numbers)

    def extract_page(
        self,
        page: pymupdf.Page,
        ocr_config: OCRConfig,
    ) -> OcrResult:
        native_text = page.get_text()
        text, text_page, attempted = self._extract_page_text(
            page,
            native_text,
            page.number + 1,
            ocr_config,
        )
        return OcrResult(
            page_number=page.number + 1,
            text=text,
            metadata=extract_text_metadata(self._extract_text_spans(page, text_page)),
            ocr_attempted=attempted,
            native_fallback=attempted and text_page is None,
        )

    @staticmethod
    def _extract_text_spans(
        page: pymupdf.Page,
        text_page: pymupdf.TextPage | None = None,
    ) -> list[TextSpan]:
        page_data = cast(
            PyMuPDFTextPageData,
            page.get_text("dict", textpage=text_page),
        )
        return [
            span
            for block in page_data.get("blocks", [])
            for line in block.get("lines", [])
            for span in line.get("spans", [])
        ]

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
                language=ocr_config.ocr_language.value,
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
