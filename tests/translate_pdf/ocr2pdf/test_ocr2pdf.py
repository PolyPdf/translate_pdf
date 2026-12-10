from datetime import UTC, datetime
from pathlib import Path

import pytest

from translate_pdf.ocr2pdf import ocr2pdf
from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.ocr2pdf.model.ocr_config import OCRConfig
from translate_pdf.ocr2pdf.providers.ocr_provider import OcrProvider
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.model.document import Document


class FakeProvider(OcrProvider):
    @property
    def name(self) -> str:
        return "test"

    def extract_pages(self, input_path, ocr_config, page_numbers=None):
        yield from ()

    def get_page_count(self, input_path: Path) -> int | None:
        return self.pages

    def __init__(self, pages: int | None) -> None:
        self.pages = pages


def _document(path: Path, *, page_count: int = 4) -> Document:
    now = datetime.now(UTC)
    return Document(7, "original.pdf", path.as_posix(), b"digest", page_count, now, now)


def _metadata() -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        run_id=1,
        document_id=7,
        ocr_provider="test",
        duration_seconds=0.0,
        success=True,
        needed_ocr=False,
        status="OK",
        error_list=[],
        artifacts=[],
        token_usage={
            "promptTokens": 0,
            "completionTokens": 0,
            "totalTokens": 0,
            "calls": 0,
            "reportedCalls": 0,
        },
        data=[],
    )


def _patch_common(
    monkeypatch: pytest.MonkeyPatch,
    *,
    existing: Document | None = None,
    get_pages: int | None = 3,
    registered: Document | None = None,
) -> dict[str, list[object]]:
    calls: dict[str, list[object]] = {"stored": [], "created": [], "processed": []}
    monkeypatch.setattr(ocr2pdf, "sha256_file", lambda _: b"digest")
    monkeypatch.setattr(ocr2pdf, "get_document_by_sha256", lambda _: existing)

    def store(source: Path, output: Path, digest: bytes) -> Path:
        calls["stored"].append(source)
        return source

    monkeypatch.setattr(ocr2pdf, "store_document_file", store)
    monkeypatch.setattr(ocr2pdf, "get_pdf_page_count", lambda _: 2)
    monkeypatch.setattr(
        ocr2pdf,
        "get_or_create_document",
        lambda *args: calls["created"].append(args) or registered,
    )
    monkeypatch.setattr(ocr2pdf, "hash_ocr_configuration", lambda *args: b"config")
    monkeypatch.setattr(
        ocr2pdf,
        "get_output_file_name",
        lambda path, feature, name, *, create_parent: path / f"{name}.txt",
    )
    monkeypatch.setattr(ocr2pdf, "create_processing_run", lambda *args: 1)
    monkeypatch.setattr(
        ocr2pdf,
        "process_pdf_text_extraction",
        lambda *args, **kwargs: calls["processed"].append((args, kwargs)) or _metadata(),
    )
    return calls


def test_missing_input_is_rejected(tmp_path: Path) -> None:
    context = FileContext.from_name("missing", tmp_path / "missing.pdf", tmp_path)
    config = OCRConfig()
    provider = FakeProvider(2)
    with pytest.raises(FileNotFoundError):
        ocr2pdf.run_ocr2pdf_step(context, config, provider)


def test_new_document_uses_provider_page_count_and_creates_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    input_file = tmp_path / "source.pdf"
    input_file.write_bytes(pdf_content)
    context = FileContext.from_name("source", input_file, tmp_path / "out")
    calls = _patch_common(monkeypatch, registered=_document(input_file))

    result = ocr2pdf.run_ocr2pdf_step(
        context,
        OCRConfig(),
        FakeProvider(6),
        run_path=tmp_path / "run",
        write_artifacts=False,
        app_config_summary={"key": "value"},
    )

    assert result.success
    assert calls["stored"] == [input_file]
    assert calls["created"][0][3] == 6
    assert calls["processed"][0][1]["write_artifacts"] is False


@pytest.mark.parametrize("provider_pages", [None, 0])
def test_new_document_falls_back_to_pdf_page_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider_pages: int | None,
    pdf_content: bytes,
) -> None:
    input_file = tmp_path / "source.pdf"
    input_file.write_bytes(pdf_content)
    calls = _patch_common(monkeypatch, registered=_document(input_file))

    ocr2pdf.run_ocr2pdf_step(
        FileContext.from_name("source", input_file, tmp_path / "out"),
        OCRConfig(),
        FakeProvider(provider_pages),
        run_path=tmp_path / "run",
    )

    assert calls["created"][0][3] == 2


def test_valid_cached_document_is_used_when_already_at_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    cached_file = tmp_path / "cache.pdf"
    cached_file.touch()
    input_file = tmp_path / "source.pdf"
    input_file.write_bytes(pdf_content)
    existing = _document(cached_file, page_count=8)
    calls = _patch_common(monkeypatch, existing=existing, registered=existing)
    monkeypatch.setattr(ocr2pdf, "get_document_file_path", lambda *_: cached_file)

    ocr2pdf.run_ocr2pdf_step(
        FileContext.from_name("source", input_file, tmp_path / "out"),
        OCRConfig(),
        FakeProvider(1),
        run_path=tmp_path / "run",
    )

    assert calls["stored"] == []
    assert calls["created"][0][3] == 8


def test_valid_cached_document_is_copied_to_target_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    cached_file = tmp_path / "cache.pdf"
    cached_file.touch()
    input_file = tmp_path / "source.pdf"
    input_file.write_bytes(pdf_content)
    existing = _document(cached_file, page_count=8)
    calls = _patch_common(monkeypatch, existing=existing, registered=existing)
    target_file = tmp_path / "target-cache.pdf"
    monkeypatch.setattr(ocr2pdf, "get_document_file_path", lambda *_: target_file)

    ocr2pdf.run_ocr2pdf_step(
        FileContext.from_name("source", input_file, tmp_path / "out"),
        OCRConfig(),
        FakeProvider(1),
        run_path=tmp_path / "run",
    )

    assert calls["stored"] == [cached_file]


def test_invalid_cached_document_is_replaced_and_missing_registration_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    cached_file = tmp_path / "stale.pdf"
    cached_file.touch()
    input_file = tmp_path / "source.pdf"
    input_file.write_bytes(pdf_content)
    calls = _patch_common(monkeypatch, existing=_document(cached_file), registered=None)
    digests = iter([b"digest", b"stale-digest"])
    monkeypatch.setattr(ocr2pdf, "sha256_file", lambda _: next(digests))
    context = FileContext.from_name("source", input_file, tmp_path / "out")
    config = OCRConfig()
    provider = FakeProvider(2)

    with pytest.raises(RuntimeError, match="registration failed"):
        ocr2pdf.run_ocr2pdf_step(
            context,
            config,
            provider,
            run_path=tmp_path / "run",
        )

    assert calls["stored"] == [input_file]


def test_unpersisted_source_reuses_existing_document_page_count(
    tmp_path: Path,
) -> None:
    input_file = tmp_path / "source.pdf"

    result = ocr2pdf._resolve_source_file(
        input_file,
        tmp_path / "out",
        b"digest",
        _document(tmp_path / "cached.pdf", page_count=9),
        FakeProvider(None),
        False,
    )

    assert result == (input_file, 9)


def test_unpersisted_source_without_document_counts_pages(tmp_path: Path) -> None:
    input_file = tmp_path / "source.pdf"

    result = ocr2pdf._resolve_source_file(
        input_file,
        tmp_path / "out",
        b"digest",
        None,
        FakeProvider(5),
        False,
    )

    assert result == (input_file, 5)


def test_cached_document_without_file_path_is_not_reused(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    document = Document(7, "original.pdf", None, b"digest", 4, now, now)

    assert ocr2pdf._stored_file_path(document, b"digest") is None
