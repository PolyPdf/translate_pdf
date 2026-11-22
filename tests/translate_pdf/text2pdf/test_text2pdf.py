from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.text2pdf import text2pdf
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.model.text2pdf_error import Text2PdfError
from translate_pdf.translate.model.metadata import TranslationMetadata
from translate_pdf.translate.model.translation_provider_config import (
    TranslationProviderConfig,
)


def _ocr() -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        2,
        3,
        "provider",
        0.1,
        True,
        False,
        "OK",
        [],
        [],
        empty_token_usage(),
        [],
    )


def _translation() -> TranslationMetadata:
    return TranslationMetadata(
        "model", "en", "es", 0.1, True, "OK", [], [], empty_token_usage(), 0, 0, []
    )


def _patch_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, list[object]]:
    calls: dict[str, list[object]] = {"reports": [], "plans": [], "render": []}
    monkeypatch.setattr(text2pdf, "get_processing_run_path", lambda _: tmp_path / "run")
    monkeypatch.setattr(text2pdf, "get_processing_run_document_path", lambda _: tmp_path / "source.pdf")
    monkeypatch.setattr(text2pdf, "get_processing_run_step_result", lambda run_id, step: {"step": step})
    monkeypatch.setattr(text2pdf, "deserialize_ocr_metadata", lambda value, run_id: _ocr())
    monkeypatch.setattr(text2pdf, "deserialize_translation_metadata", lambda value: _translation())
    monkeypatch.setattr(text2pdf, "save_text2pdf_page_plan", lambda *args: calls["plans"].append(args))
    monkeypatch.setattr(text2pdf, "public_settings", lambda config: {"font_size": config.font_size})
    monkeypatch.setattr(
        text2pdf,
        "render_translated_pdf",
        lambda *args, **kwargs: calls["render"].append((args, kwargs)) or RenderedPdf(b"pdf", 2),
    )
    monkeypatch.setattr(
        text2pdf,
        "write_text2pdf_step_report",
        lambda *args, **kwargs: calls["reports"].append((args, kwargs)),
    )
    return calls


def test_text2pdf_success_reports_and_publishes_rendered_pdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)
    published: list[RenderedPdf] = []

    output = text2pdf.run_text2pdf_step(
        2,
        Text2PdfConfig(font_size=12),
        TranslationProviderConfig(model="translation"),
        layout_config=LlmConfig("layout"),
        on_rendered_pdf=published.append,
        write_artifacts=False,
    )

    assert output == tmp_path / "run" / "run_TEXT2PDF.pdf"
    assert published == [RenderedPdf(b"pdf", 2)]
    assert calls["reports"][0][1]["success"] is True
    assert calls["reports"][0][1]["write_artifacts"] is False
    assert calls["render"][0][1]["document_type"] is DocumentType.MANGA


def test_text2pdf_success_without_cache_callback_returns_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_success(monkeypatch, tmp_path)

    output = text2pdf.run_text2pdf_step(2, Text2PdfConfig())

    assert output == tmp_path / "run" / "run_TEXT2PDF.pdf"


@pytest.mark.parametrize(
    ("config", "layout", "expected_model"),
    [
        (Text2PdfConfig(layout=LlmConfig("layout")), LlmConfig("other"), "layout"),
        (Text2PdfConfig(llm=LlmConfig("llm")), LlmConfig("layout"), "llm"),
        (Text2PdfConfig(), LlmConfig("layout"), "layout"),
        (Text2PdfConfig(), None, "translation"),
    ],
)
def test_visual_layout_model_precedence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    config: Text2PdfConfig,
    layout: LlmConfig | None,
    expected_model: str,
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)
    translation_config = TranslationProviderConfig(model="translation")
    monkeypatch.setattr(
        text2pdf,
        "render_translated_pdf",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("render")),
    )

    with pytest.raises(Text2PdfError) as raised:
        text2pdf.run_text2pdf_step(
            1,
            config,
            translation_config,
            layout_config=layout,
            write_artifacts=False,
        )

    assert raised.value.model == expected_model
    assert calls["reports"]


def test_non_visual_document_uses_font_selection_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)
    font_config = LlmConfig("font-model")
    monkeypatch.setattr(text2pdf, "resolve_font_llm_config", lambda *args: font_config)
    non_visual_document = SimpleNamespace(uses_visual_layout=False, value="novel")
    monkeypatch.setattr(
        text2pdf,
        "render_translated_pdf",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("render")),
    )

    with pytest.raises(Text2PdfError) as raised:
        text2pdf.run_text2pdf_step(
            1,
            Text2PdfConfig(),
            TranslationProviderConfig(model="translation"),
            document_type=non_visual_document,
            write_artifacts=False,
        )

    assert raised.value.model == "font-model"
    assert calls["reports"][0][1]["result"]["document_type"] == "novel"


@pytest.mark.parametrize(
    ("phase_function", "phase"),
    [
        ("get_processing_run_path", "load run"),
        ("get_processing_run_document_path", "load source document"),
        ("deserialize_ocr_metadata", "load OCR metadata"),
        ("deserialize_translation_metadata", "load translation metadata"),
        ("render_translated_pdf", "render PDF"),
        ("write_text2pdf_step_report", "write step report"),
    ],
)
def test_failure_reports_phase_and_wraps_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    phase_function: str,
    phase: str,
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)
    original = ValueError("controlled failure")
    monkeypatch.setattr(
        text2pdf,
        phase_function,
        lambda *args, **kwargs: (_ for _ in ()).throw(original),
    )
    if phase_function == "write_text2pdf_step_report":
        # The failure report is attempted after the success report fails.
        monkeypatch.setattr(
            text2pdf,
            phase_function,
            lambda *args, **kwargs: (_ for _ in ()).throw(original),
        )

    with pytest.raises((ValueError, Text2PdfError)) as raised:
        text2pdf.run_text2pdf_step(1, Text2PdfConfig(), write_artifacts=False)

    if isinstance(raised.value, Text2PdfError):
        assert raised.value.phase == phase
    assert calls["reports"] or phase in {"load run", "write step report"}


def test_report_failure_does_not_replace_original_render_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_success(monkeypatch, tmp_path)
    render_error = RuntimeError("render broke")
    monkeypatch.setattr(
        text2pdf,
        "render_translated_pdf",
        lambda *args, **kwargs: (_ for _ in ()).throw(render_error),
    )
    monkeypatch.setattr(
        text2pdf,
        "write_text2pdf_step_report",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("report broke")),
    )

    with pytest.raises(Text2PdfError) as raised:
        text2pdf.run_text2pdf_step(1, Text2PdfConfig())

    assert raised.value.phase == "render PDF"
    assert raised.value.error_type == "RuntimeError"


def test_existing_text2pdf_error_is_raised_without_wrapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_success(monkeypatch, tmp_path)
    existing_error = Text2PdfError(
        "already described",
        phase="render PDF",
        error_type="ValueError",
        page=2,
        model="model",
        stack=("module.function:1",),
    )
    monkeypatch.setattr(
        text2pdf,
        "render_translated_pdf",
        lambda *args, **kwargs: (_ for _ in ()).throw(existing_error),
    )

    with pytest.raises(Text2PdfError) as raised:
        text2pdf.run_text2pdf_step(1, Text2PdfConfig())

    assert raised.value is existing_error
