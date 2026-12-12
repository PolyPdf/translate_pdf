from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from translate_pdf.end2end.model.end2end_config import End2EndConfig
from translate_pdf.end2end.utils import pipeline
from translate_pdf.end2end.utils.pipeline import run_pipeline
from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.language.model.language import Language
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf

from .helpers import make_case, make_pdf

type CallRecord = tuple[str, tuple[object, ...], dict[str, object]]
type PipelineEvents = tuple[
    list[CallRecord],
    list[tuple[int, bytes]],
    list[tuple[tuple[Path, ...], bytes]],
]


def _setup_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    *,
    ocr_success: bool = True,
    translation_success: bool = True,
    render_pdf: bool = True,
    render_error: Exception | None = None,
) -> PipelineEvents:
    calls: list[CallRecord] = []
    saved: list[tuple[int, bytes]] = []
    exports: list[tuple[tuple[Path, ...], bytes]] = []
    ocr_result = SimpleNamespace(run_id=7, success=ocr_success)
    translation_result = SimpleNamespace(success=translation_success)

    def ocr_step(*args: object, **kwargs: object) -> SimpleNamespace:
        calls.append(("ocr", args, kwargs))
        return ocr_result

    def translate_step(*args: object, **kwargs: object) -> SimpleNamespace:
        calls.append(("translate", args, kwargs))
        return translation_result

    def render_step(
        run_id: int,
        text2pdf_config: object,
        translation_config: object,
        *,
        layout_config: object,
        layout_cache_enabled: bool,
        on_rendered_pdf: Callable[[RenderedPdf], None],
        write_artifacts: bool,
    ) -> None:
        calls.append(
            (
                "render",
                (run_id, text2pdf_config, translation_config),
                {
                    "layout_config": layout_config,
                    "layout_cache_enabled": layout_cache_enabled,
                    "on_rendered_pdf": on_rendered_pdf,
                    "write_artifacts": write_artifacts,
                },
            )
        )
        if render_pdf:
            on_rendered_pdf(RenderedPdf(make_pdf(("translated",)), 1))
        if render_error is not None:
            raise render_error

    monkeypatch.setattr(pipeline, "run_ocr2pdf_step", ocr_step)
    monkeypatch.setattr(pipeline, "run_translate_step", translate_step)
    monkeypatch.setattr(pipeline, "run_text2pdf_step", render_step)
    monkeypatch.setattr(pipeline.OcrProviderFactory, "create", lambda *args: "ocr-provider")
    monkeypatch.setattr(pipeline.TranslationProviderFactory, "create", lambda *args: "translation-provider")

    def link_run(attempt_id: int, run_id: int) -> None:
        calls.append(("link", (attempt_id, run_id), {}))

    def save_pdf(attempt_id: int, content: bytes) -> None:
        saved.append((attempt_id, content))

    def export_pdf(paths: Sequence[Path], content: bytes) -> None:
        exports.append((tuple(paths), content))

    monkeypatch.setattr(pipeline, "link_run", link_run)
    monkeypatch.setattr(pipeline, "save_pdf", save_pdf)
    monkeypatch.setattr(pipeline, "export_pdf", export_pdf)
    monkeypatch.setattr(pipeline, "get_processing_run_steps", lambda run: [{"step": "ocr"}])
    return calls, saved, exports


def test_pipeline_runs_steps_with_case_language_and_persists_pdf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls, saved, exports = _setup_pipeline(monkeypatch)
    case = make_case(tmp_path, source_language=Language.ENGLISH)
    config = AppConfig(end2end=End2EndConfig(final_language=Language.SPANISH))
    log_file = tmp_path / "end2end.log"
    result = run_pipeline(case, config, tmp_path / "steps", 8, tmp_path / "latest.pdf", tmp_path / "run.pdf", log_file)
    assert result.success is True
    assert result.run_id == 7
    assert result.pdf is not None
    assert result.steps == [{"step": "ocr"}]
    ocr_call = next(call for call in calls if call[0] == "ocr")
    assert ocr_call[1][1].ocr_language is Language.ENGLISH
    assert ocr_call[2]["run_log_path"] == log_file
    translation_call = next(call for call in calls if call[0] == "translate")
    assert translation_call[1][1:] == ("eng", "spa")
    assert saved[0][0] == 8
    assert exports[0][0] == (tmp_path / "latest.pdf", tmp_path / "run.pdf")


def test_pipeline_without_run_copy_and_without_rendered_pdf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, _, exports = _setup_pipeline(monkeypatch, render_pdf=False)
    result = run_pipeline(
        make_case(tmp_path),
        AppConfig(),
        tmp_path / "steps",
        9,
        tmp_path / "latest.pdf",
    )
    assert result.success is False
    assert result.pdf is None
    assert exports == []


@pytest.mark.parametrize(
    ("ocr_success", "translation_success", "error_type"),
    [(False, True, "RuntimeError"), (True, False, "RuntimeError")],
)
def test_pipeline_records_failed_step_and_keeps_run_steps(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    ocr_success: bool,
    translation_success: bool,
    error_type: str,
) -> None:
    _setup_pipeline(monkeypatch, ocr_success=ocr_success, translation_success=translation_success)
    result = run_pipeline(make_case(tmp_path), AppConfig(), tmp_path / "steps", 2, tmp_path / "out.pdf")
    assert result.success is False
    assert result.errors == [f"Pipeline failed: {error_type}"]
    assert result.steps == [{"step": "ocr"}]


def test_pipeline_catches_provider_exception_and_renderer_exception(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, saved, _ = _setup_pipeline(monkeypatch, render_error=ValueError("sensitive content"))
    result = run_pipeline(make_case(tmp_path), AppConfig(), tmp_path / "steps", 2, tmp_path / "out.pdf")
    assert result.success is False
    assert result.pdf is not None
    assert result.errors == ["Pipeline failed: ValueError"]
    assert saved

    _setup_pipeline(monkeypatch)
    monkeypatch.setattr(pipeline, "run_ocr2pdf_step", lambda *args, **kwargs: (_ for _ in ()).throw(LookupError("private text")))
    result = run_pipeline(make_case(tmp_path / "other"), AppConfig(), tmp_path / "steps", 3, tmp_path / "out.pdf")
    assert result.run_id is None
    assert result.steps == []
    assert result.errors == ["Pipeline failed: LookupError"]
