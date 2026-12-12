from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.sdk.v1.model.sdk_config import SdkConfig
from translate_pdf.sdk.v1.utils import translation_sdk as sdk_module
from translate_pdf.sdk.v1.utils.translation_sdk import TranslationSDK
from translate_pdf.shared.config.database import DatabaseConfig
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.shared.pdf.model.pdf_validation_error import PdfValidationError
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.translate.model.metadata import TranslationMetadata


def _ocr(success: bool = True) -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(1, 2, "fake", 0.0, success, False, "OK", [], [], empty_token_usage(), [])


def _translation() -> TranslationMetadata:
    return TranslationMetadata("model", "eng", "spa", 0.0, True, "OK", [], [], empty_token_usage(), 0, 0, [])


def _sdk(config: SdkConfig | None = None) -> TranslationSDK:
    return TranslationSDK(DatabaseConfig("host", 5432, "db", "user", "secret"), config)


def test_prepare_input_bytes_and_path(tmp_path: Path) -> None:
    client = _sdk()
    staged = client._prepare_input(b"pdf", tmp_path, "nested/name.pdf")
    assert staged == tmp_path / "name.pdf"
    assert staged.read_bytes() == b"pdf"
    source = tmp_path / "source.pdf"
    source.write_bytes(b"pdf")
    assert client._prepare_input(source, tmp_path, None) == source.resolve()
    with pytest.raises(ValueError, match="only used"):
        client._prepare_input(source, tmp_path, "named.pdf")
    with pytest.raises(ValueError, match="end with .pdf"):
        client._prepare_input(b"pdf", tmp_path, "wrong.txt")


def test_prepare_input_rejects_oversized_bytes_before_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sdk_module, "MAX_PDF_SIZE_BYTES", 3)

    with pytest.raises(PdfValidationError, match="size limit"):
        _sdk()._prepare_input(b"four", tmp_path, None)

    assert list(tmp_path.iterdir()) == []


def test_translate_cache_hit_returns_cached_result(
    monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    monkeypatch.setattr(sdk_module, "build_final_pdf_cache_settings", lambda *args: {})
    monkeypatch.setattr(sdk_module, "hash_final_pdf_cache_settings", lambda _: "key")
    monkeypatch.setattr(sdk_module, "save_cached_pdf", lambda *args: None)
    monkeypatch.setattr(sdk_module, "load_cached_final_pdf", lambda _: RenderedPdf(pdf_content, 3))
    monkeypatch.setattr(sdk_module, "run_ocr2pdf_step", lambda *args, **kwargs: pytest.fail("OCR should not run"))

    result = _sdk().translate(pdf_content)

    assert result.content == pdf_content
    assert result.page_count == 3
    assert result.cache_hit


def test_translate_generates_and_persists_pdf(
    monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    monkeypatch.setattr(sdk_module, "build_final_pdf_cache_settings", lambda *args: {"setting": 1})
    monkeypatch.setattr(sdk_module, "hash_final_pdf_cache_settings", lambda _: "key")
    monkeypatch.setattr(sdk_module, "load_cached_final_pdf", lambda _: None)
    monkeypatch.setattr(sdk_module, "save_cached_pdf", lambda *args: None)
    client = _sdk()
    monkeypatch.setattr(client, "_run_ocr", lambda *args: _ocr())
    monkeypatch.setattr(client, "_run_translation", lambda *args: _translation())

    def render(*args: object, **kwargs: object) -> None:
        callback = cast(Callable[[RenderedPdf], None], kwargs["on_rendered_pdf"])
        callback(RenderedPdf(pdf_content, 2))

    monkeypatch.setattr(sdk_module, "run_text2pdf_step", render)
    result = client.translate(pdf_content)

    assert result.content == pdf_content
    assert result.page_count == 2
    assert result.cache_hit is False


def test_translate_requires_artifact_directory_when_retaining_steps() -> None:
    client = _sdk()
    with pytest.raises(ValueError, match="artifact_directory"):
        client.translate(b"%PDF-1", write_artifacts=True)


def test_translate_returns_rendered_pdf_from_renderer_callback(
    monkeypatch: pytest.MonkeyPatch, pdf_content: bytes
) -> None:
    config = SdkConfig(no_cache=True)
    client = _sdk(config)
    monkeypatch.setattr(client, "_run_ocr", lambda *args: _ocr())
    monkeypatch.setattr(client, "_run_translation", lambda *args: _translation())
    monkeypatch.setattr(sdk_module, "build_final_pdf_cache_settings", lambda *args: {})
    monkeypatch.setattr(sdk_module, "hash_final_pdf_cache_settings", lambda _: "key")
    monkeypatch.setattr(sdk_module, "save_cached_pdf", lambda *args: None)

    def render(*args: object, **kwargs: object) -> None:
        callback = cast(Callable[[RenderedPdf], None], kwargs["on_rendered_pdf"])
        callback(RenderedPdf(pdf_content, 1))

    monkeypatch.setattr(sdk_module, "run_text2pdf_step", render)

    assert client.translate(pdf_content).content == pdf_content


def test_ocr_and_translation_helpers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = _sdk()
    monkeypatch.setattr(sdk_module.OcrProviderFactory, "create", lambda *args: "ocr")
    monkeypatch.setattr(sdk_module, "run_ocr2pdf_step", lambda *args, **kwargs: _ocr())
    from translate_pdf.shared.file_context.model.file_context import FileContext
    context = FileContext("doc", tmp_path / "source.pdf", tmp_path)
    assert client._run_ocr(context, tmp_path, {}, False).success

    monkeypatch.setattr(sdk_module.TranslationProviderFactory, "create", lambda *args: "translator")
    monkeypatch.setattr(sdk_module, "run_translate_step", lambda *args, **kwargs: _translation())
    assert client._run_translation(_ocr(), tmp_path, False).success
    monkeypatch.setattr(sdk_module, "run_ocr2pdf_step", lambda *args, **kwargs: _ocr(False))
    with pytest.raises(RuntimeError, match="OCR step failed"):
        client._run_ocr(context, tmp_path, {}, False)
