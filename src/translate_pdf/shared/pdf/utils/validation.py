import os
import re
import stat
from pathlib import Path

import pymupdf

from ..model.constant import (
    MAX_PDF_PAGE_COUNT,
    MAX_PDF_SIZE_BYTES,
    MAX_PDF_SIZE_MIB,
    PDF_EOF_MARKER,
    PDF_HEADER_PATTERN,
    PDF_HEADER_READ_SIZE,
    PDF_TRAILER_READ_SIZE,
    PDF_WHITESPACE,
)
from ..model.pdf_validation_error import PdfValidationError


def validate_pdf(input_path: Path) -> None:
    """Validate original inputs before consulting caches or processing pages."""
    _validate_pdf_file(input_path)
    try:
        with pymupdf.open(input_path) as document:
            _validate_pdf_document(document)
    except PdfValidationError:
        raise
    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
        # Native parser errors can contain document data; expose only a fixed reason.
        raise PdfValidationError("Input PDF could not be parsed safely") from None


def _validate_pdf_file(input_path: Path) -> None:
    if input_path.suffix.lower() != ".pdf":
        raise PdfValidationError("Input file must have a .pdf extension")
    file_stat = input_path.stat()
    if not stat.S_ISREG(file_stat.st_mode):
        raise PdfValidationError("Input PDF must be a regular file")
    if file_stat.st_size == 0:
        raise PdfValidationError("Input PDF must not be empty")
    if file_stat.st_size > MAX_PDF_SIZE_BYTES:
        raise PdfValidationError(
            f"Input PDF exceeds the {MAX_PDF_SIZE_MIB} MiB size limit"
        )

    with input_path.open("rb") as source:
        if re.match(PDF_HEADER_PATTERN, source.read(PDF_HEADER_READ_SIZE)) is None:
            raise PdfValidationError("Input file has an invalid PDF signature")
        source.seek(-min(file_stat.st_size, PDF_TRAILER_READ_SIZE), os.SEEK_END)
        if not source.read().rstrip(PDF_WHITESPACE).endswith(PDF_EOF_MARKER):
            raise PdfValidationError("Input PDF has a missing or invalid end marker")


def _validate_pdf_document(document: pymupdf.Document) -> None:
    if not document.is_pdf:
        raise PdfValidationError("Input file is not a PDF document")
    if document.needs_pass:
        raise PdfValidationError("Password-protected PDFs are not supported")
    metadata = document.metadata
    if metadata is None or not metadata.get("format", "").startswith("PDF "):
        raise PdfValidationError("Input file has invalid PDF format metadata")
    if document.is_repaired:
        raise PdfValidationError("Input PDF has damaged document structure")
    if document.page_count < 1:
        raise PdfValidationError("Input PDF must contain at least one page")
    if document.page_count > MAX_PDF_PAGE_COUNT:
        raise PdfValidationError("Input PDF exceeds the 1500 page limit")
    for page_number in range(document.page_count):
        page = document.load_page(page_number)
        if page.rect.is_empty or page.rect.is_infinite:
            raise PdfValidationError("Input PDF contains an invalid page")
    if document.is_repaired:
        raise PdfValidationError("Input PDF has damaged page structure")
