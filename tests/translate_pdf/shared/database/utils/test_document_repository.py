import hashlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Self

import pymupdf
import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.shared.database.utils import document_repository as repository
from translate_pdf.shared.model.extraction_quality import ExtractionQuality
from translate_pdf.shared.model.page_extraction_method import PageExtractionMethod


class Cursor:
    def __init__(
        self,
        one: tuple[object, ...] | None = None,
        many: Sequence[tuple[object, ...]] = (),
        rowcount: int = 1,
    ) -> None:
        self.one = one
        self.many = many
        self.rowcount = rowcount
        self.calls: list[tuple[str, tuple[object, ...] | None]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        self.calls.append((query, params))

    def fetchone(self) -> tuple[object, ...] | None:
        return self.one

    def fetchall(self) -> Sequence[tuple[object, ...]]:
        return self.many


class Connection:
    def __init__(self, cursor: Cursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def cursor(self) -> Cursor:
        return self._cursor


@contextmanager
def _connection(cursor: Cursor) -> Iterator[Connection]:
    yield Connection(cursor)


def _patch_connection(monkeypatch: pytest.MonkeyPatch, cursor: Cursor) -> None:
    monkeypatch.setattr(repository, "open_connection", lambda: _connection(cursor))


def test_pdf_helpers_and_ocr_cache_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.pdf"
    document = pymupdf.open()
    document.new_page()
    document.save(source)
    document.close()
    assert repository.get_pdf_page_count(source) == 1
    assert repository.sha256_file(source) == hashlib.sha256(source.read_bytes()).digest()
    class EmptyPdf:
        page_count = 0

        def __enter__(self) -> Self:
            return self

        def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
            return False

    monkeypatch.setattr(repository.pymupdf, "open", lambda path: EmptyPdf())
    with pytest.raises(ValueError, match="at least one page"):
        repository.get_pdf_page_count(tmp_path / "empty.pdf")

    local_hash = repository.hash_ocr_configuration("pymupdf", OCRConfig(max_workers=1))
    other_workers_hash = repository.hash_ocr_configuration("pymupdf", OCRConfig(max_workers=7))
    assert local_hash == other_workers_hash
    llm_hash = repository.hash_ocr_configuration("llm_ocr", OCRConfig())
    assert llm_hash != local_hash


def test_document_repository_create_and_lookup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cursor = Cursor(one=(1, "doc.pdf", str(tmp_path / "doc.pdf"), memoryview(b"hash"), "2", datetime.now(), datetime.now()))
    _patch_connection(monkeypatch, cursor)
    document = repository.get_or_create_document(tmp_path / "doc.pdf", "doc.pdf", b"hash", 2)
    assert document.id == 1
    assert document.file_sha256 == b"hash"
    assert repository.get_document_by_sha256(b"hash") == document
    cursor.one = None
    assert repository.get_document_by_sha256(b"missing") is None
    with pytest.raises(RuntimeError):
        repository.get_or_create_document(tmp_path / "doc.pdf", "doc.pdf", b"hash", 2)
    for row in ((1,), (True, "a", "b", b"h", 1, None, None)):
        with pytest.raises((RuntimeError, TypeError)):
            repository._document_from_row(row)


def test_cached_pages_filters_integrity_and_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = Cursor()
    _patch_connection(monkeypatch, cursor)
    page = PageMetadata(1, [TextMetadata("hello", "Serif", "9px", BoundingBox(1, 2, 3, 4))])
    metadata = repository._page_metadata_to_dict(page)
    content_hash = hashlib.sha256(b"native text").digest()
    cursor.many = [
        (1, "native text", content_hash, "NATIVE", metadata),
        (2, "tampered", content_hash, "OCR", {"page": 2, "text": []}),
        (3, "valid hash", hashlib.sha256(b"valid hash").digest(), "bad", {"page": 3, "text": []}),
        (0, "zero", hashlib.sha256(b"zero").digest(), "NATIVE", {"page": 0, "text": []}),
        (4, "mismatch", hashlib.sha256(b"mismatch").digest(), "NATIVE", {"page": 5, "text": []}),
        (6, "bad json shape", hashlib.sha256(b"bad json shape").digest(), "NATIVE", None),
    ]
    cached = repository.load_cached_pages(1, b"config")
    assert set(cached) == {1}
    assert cached[1].metadata == page
    assert repository._page_metadata_to_dict(page)["page"] == 1
    assert repository._page_metadata_from_json({"page": "7", "text": []}) == PageMetadata(7, [])


def test_page_extraction_persistence_and_metadata_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = Cursor()
    _patch_connection(monkeypatch, cursor)
    repository.begin_page_extractions(1, [], b"config")
    assert cursor.calls == []
    repository.begin_page_extraction(1, 2, b"config")
    repository.begin_page_extractions(1, [2, 3], b"config")
    page = PageMetadata(2, [TextMetadata("text", None, "10px", BoundingBox(0, 1, 2, 3))])
    repository.save_page_extraction(
        1, 2, "content", b"config", PageExtractionMethod.OCR, ExtractionQuality.PASSED, page
    )
    assert cursor.calls[-1][1][0] == "content"
    cursor.rowcount = 0
    with pytest.raises(RuntimeError):
        repository.save_page_extraction(
            1, 2, "content", b"config", PageExtractionMethod.OCR, ExtractionQuality.PASSED, page
        )
    repository.fail_page_extractions(1, "x" * 2000)
    assert len(cursor.calls[-1][1][0]) == 1000

    for raw in (None, [], {"page": True, "text": []}, {"page": 1, "text": None}, {"page": 1, "text": [None]}, {"page": 1, "text": [{"boundingBox": None}]}, {"page": 1, "text": [{"boundingBox": {}, "fontFamily": 4}]}, {"page": 1, "text": [{"boundingBox": {}, "fontFamily": None, "fontSize": 4}]}, {"page": 1, "text": [{"boundingBox": {"x": float("inf")}, "fontFamily": None, "fontSize": "10px", "text": "x"}]}):
        with pytest.raises((KeyError, TypeError, ValueError)):
            repository._page_metadata_from_json(raw)
    assert repository._as_int("3") == 3
    for value in (True, 3.2, None):
        with pytest.raises(TypeError):
            repository._as_int(value)
    assert repository._as_bytes(memoryview(b"a")) == b"a"
    assert repository._as_bytes(b"a") == b"a"
    with pytest.raises(TypeError):
        repository._as_bytes("a")
    assert repository._as_float("1.5") == 1.5
    for value in (True, float("nan"), None):
        with pytest.raises((TypeError, ValueError)):
            repository._as_float(value)
