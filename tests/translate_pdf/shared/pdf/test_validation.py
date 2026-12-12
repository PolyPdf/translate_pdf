from pathlib import Path
from traceback import format_exception
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock

import pymupdf
import pytest

from translate_pdf.shared.pdf.model.pdf_validation_error import PdfValidationError
from translate_pdf.shared.pdf.utils import validation
from translate_pdf.shared.pdf.utils.validation import validate_pdf


def test_accepts_uppercase_pdf_without_optional_metadata(
    tmp_path: Path, pdf_content: bytes
) -> None:
    source = tmp_path / "source.PDF"
    source.write_bytes(pdf_content + b"\t \r\n")

    validate_pdf(source)


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("document.txt", b"%PDF-1.7\n%%EOF\n", r"must have a \.pdf extension"),
        ("empty.pdf", b"", "must not be empty"),
        ("renamed.pdf", b"plain text", "invalid PDF signature"),
        ("truncated.pdf", b"%PDF-1.7\n", "missing or invalid end marker"),
    ],
)
def test_rejects_invalid_files_before_opening_the_parser(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    content: bytes,
    message: str,
) -> None:
    source = tmp_path / filename
    source.write_bytes(content)
    monkeypatch.setattr(pymupdf, "open", lambda _: pytest.fail("opened invalid input"))

    with pytest.raises(PdfValidationError, match=message):
        validate_pdf(source)


def test_rejects_directory_with_pdf_extension(tmp_path: Path) -> None:
    directory = tmp_path / "directory.pdf"
    directory.mkdir()

    with pytest.raises(PdfValidationError, match="must be a regular file"):
        validate_pdf(directory)


def test_rejects_oversized_pdf_before_opening_parser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "oversized.pdf"
    source.write_bytes(b"12345")
    monkeypatch.setattr(validation, "MAX_PDF_SIZE_BYTES", 4)
    monkeypatch.setattr(pymupdf, "open", lambda _: pytest.fail("opened oversized input"))

    with pytest.raises(PdfValidationError, match="size limit"):
        validate_pdf(source)


def test_rejects_extra_data_after_pdf_end_marker(
    tmp_path: Path, pdf_content: bytes
) -> None:
    source = tmp_path / "appended.pdf"
    source.write_bytes(pdf_content + b"extra data")

    with pytest.raises(PdfValidationError, match="missing or invalid end marker"):
        validate_pdf(source)


def test_rejects_a_pdf_that_requires_a_password(tmp_path: Path) -> None:
    source = tmp_path / "protected.pdf"
    with pymupdf.open() as document:
        document.new_page()
        source.write_bytes(
            document.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw="owner",
                user_pw="reader",
            )
        )

    with pytest.raises(PdfValidationError, match="Password-protected PDFs"):
        validate_pdf(source)


def test_rejects_pdf_when_opening_requires_structural_repair(
    tmp_path: Path, pdf_content: bytes
) -> None:
    source = tmp_path / "damaged.pdf"
    content_before_xref_pointer, _, _ = pdf_content.rpartition(b"startxref")
    source.write_bytes(content_before_xref_pointer + b"startxref\n0\n%%EOF\n")

    with pytest.raises(PdfValidationError, match="damaged document structure"):
        validate_pdf(source)


@pytest.fixture
def parser_document(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    document = MagicMock(spec=pymupdf.Document)
    document.__enter__.return_value = document
    document.is_pdf = True
    document.needs_pass = False
    document.metadata = {"format": "PDF 1.7"}
    document.is_repaired = False
    document.page_count = 1
    pages = [SimpleNamespace(rect=pymupdf.Rect(0, 0, 10, 10))]
    document.__getitem__.side_effect = pages.__getitem__
    document.load_page.side_effect = pages.__getitem__
    monkeypatch.setattr(pymupdf, "open", lambda _: document)
    return document


@pytest.mark.parametrize(
    ("property_name", "value", "message"),
    [
        ("is_pdf", False, "not a PDF document"),
        ("metadata", None, "invalid PDF format metadata"),
        ("metadata", {"format": "EPUB"}, "invalid PDF format metadata"),
        ("page_count", 0, "must contain at least one page"),
    ],
)
def test_rejects_invalid_parser_document(
    tmp_path: Path,
    pdf_content: bytes,
    parser_document: MagicMock,
    property_name: str,
    value: object,
    message: str,
) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(pdf_content)
    setattr(parser_document, property_name, value)

    with pytest.raises(PdfValidationError, match=message):
        validate_pdf(source)


def test_rejects_pdf_over_page_limit_before_loading_pages(
    tmp_path: Path,
    pdf_content: bytes,
    parser_document: MagicMock,
) -> None:
    source = tmp_path / "too-many-pages.pdf"
    source.write_bytes(pdf_content)
    parser_document.page_count = validation.MAX_PDF_PAGE_COUNT + 1

    with pytest.raises(PdfValidationError, match="1500 page limit"):
        validate_pdf(source)

    parser_document.load_page.assert_not_called()


@pytest.mark.parametrize("rect", [pymupdf.Rect(), pymupdf.INFINITE_RECT()])
def test_rejects_invalid_page_geometry(
    tmp_path: Path,
    pdf_content: bytes,
    parser_document: MagicMock,
    rect: pymupdf.Rect,
) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(pdf_content)
    pages = [SimpleNamespace(rect=rect)]
    parser_document.__getitem__.side_effect = pages.__getitem__
    parser_document.load_page.side_effect = pages.__getitem__

    with pytest.raises(PdfValidationError, match="contains an invalid page"):
        validate_pdf(source)


def test_rejects_repairs_triggered_by_loading_pages(
    tmp_path: Path, pdf_content: bytes, parser_document: MagicMock
) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(pdf_content)
    type(parser_document).is_repaired = PropertyMock(side_effect=[False, True])

    with pytest.raises(PdfValidationError, match="damaged page structure"):
        validate_pdf(source)


def test_parser_failure_does_not_expose_document_data(
    tmp_path: Path, pdf_content: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(pdf_content)
    sensitive_detail = "private text from the document"

    def fail_to_parse(_: Path) -> pymupdf.Document:
        raise pymupdf.mupdf.FzErrorFormat(sensitive_detail)

    monkeypatch.setattr(pymupdf, "open", fail_to_parse)

    with pytest.raises(PdfValidationError, match="could not be parsed") as error:
        validate_pdf(source)

    assert sensitive_detail not in "".join(format_exception(error.value))
