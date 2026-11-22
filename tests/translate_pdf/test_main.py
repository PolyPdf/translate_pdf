import runpy
from pathlib import Path
from unittest.mock import Mock

import psycopg2
import pytest

from translate_pdf import main as application
from translate_pdf.ocr2pdf.model.llm_ocr_response_error import LlmOcrResponseError
from translate_pdf.ocr2pdf.model.metadata import Ocr2PdfMetadata
from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.config.model.app_config_error import AppConfigError
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.text2pdf.model.text2pdf_error import Text2PdfError
from translate_pdf.translate.model.metadata import TranslationMetadata
from translate_pdf.translate.model.translation_request_error import (
    TranslationRequestError,
)


def _ocr_metadata(*, success: bool = True) -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        run_id=3,
        document_id=4,
        ocr_provider="rapidocr",
        duration_seconds=0.2,
        success=success,
        needed_ocr=True,
        status="OK" if success else "ERROR",
        error_list=[] if success else ["failed"],
        artifacts=[],
        token_usage=empty_token_usage(),
        data=[],
    )


def _translation_metadata() -> TranslationMetadata:
    return TranslationMetadata(
        model="model",
        source_language="en",
        target_language="es",
        duration_seconds=0.3,
        success=True,
        status="OK",
        error_list=[],
        artifacts=[],
        token_usage=empty_token_usage(),
        cached_pages=0,
        translated_pages=0,
        data=[],
    )


def _patch_success(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    config: AppConfig | None = None,
    render: bool = True,
) -> dict[str, list[object]]:
    calls: dict[str, list[object]] = {"events": [], "stored": []}
    app_config = config or AppConfig(
        input_directory=tmp_path,
        output_directory=tmp_path / "output",
        source_language=None,
    )
    run_path = tmp_path / "output" / "run"
    monkeypatch.setattr(application, "configure_logging", lambda *args: None)
    monkeypatch.setattr(application, "load_app_config", lambda: app_config)
    monkeypatch.setattr(application, "generate_run_path", lambda _: run_path)
    monkeypatch.setattr(application, "summarize_app_config", lambda _: {"model": "x"})
    monkeypatch.setattr(application, "write_initial_run_metadata", lambda *args: calls["events"].append("initial"))
    monkeypatch.setattr(application, "write_cached_run_metadata", lambda *args: calls["events"].append("cached"))
    monkeypatch.setattr(application, "write_failed_run_metadata", lambda *args: calls["events"].append("failed"))
    monkeypatch.setattr(application, "build_final_pdf_cache_key", lambda *args: b"cache-key")
    monkeypatch.setattr(application, "find_cached_final_pdf", lambda *args: None)
    monkeypatch.setattr(application, "build_final_pdf_cache_settings", lambda *args: {"settings": True})
    monkeypatch.setattr(application, "hash_final_pdf_cache_settings", lambda _: b"cache-key")
    monkeypatch.setattr(
        application,
        "store_final_pdf",
        lambda *args: calls["stored"].append(args),
    )
    monkeypatch.setattr(application.OcrProviderFactory, "create", lambda *args: object())
    monkeypatch.setattr(application.TranslationProviderFactory, "create", lambda *args: object())
    monkeypatch.setattr(
        application,
        "run_ocr2pdf_step",
        lambda *args, **kwargs: _ocr_metadata(),
    )
    monkeypatch.setattr(
        application,
        "run_translate_step",
        lambda *args, **kwargs: _translation_metadata(),
    )

    def render_step(*args, **kwargs) -> Path:
        calls["events"].append("render")
        callback = kwargs["on_rendered_pdf"]
        if render:
            callback(RenderedPdf(b"pdf", 2))
        return run_path / "output.pdf"

    monkeypatch.setattr(application, "run_text2pdf_step", render_step)
    return calls


def test_main_success_persists_cached_pdf_and_reports_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)

    assert application.main() == 0
    assert calls["events"] == ["initial", "render"]
    assert len(calls["stored"]) == 1


def test_final_pdf_cache_hit_short_circuits_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)
    monkeypatch.setattr(application, "find_cached_final_pdf", lambda *args: tmp_path / "hit.pdf")

    assert application.main() == 0
    assert calls["events"] == ["initial", "cached"]
    assert not calls["stored"]


def test_final_cache_prepare_failure_writes_failed_run_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_success(monkeypatch, tmp_path)
    monkeypatch.setattr(
        application,
        "build_final_pdf_cache_key",
        lambda *args: (_ for _ in ()).throw(ValueError("bad input")),
    )

    assert application.main() == 1
    assert calls["events"] == ["initial", "failed"]


def test_main_rejects_invalid_pdf_before_cache_lookup_or_ocr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = AppConfig(document_name="renamed", input_directory=tmp_path)
    run_path = tmp_path / "run"
    run_path.mkdir()
    (tmp_path / "renamed.pdf").write_bytes(b"private text in a file named PDF")
    monkeypatch.setattr(application, "configure_logging", lambda *args: None)
    monkeypatch.setattr(application, "load_app_config", lambda: config)
    monkeypatch.setattr(application, "generate_run_path", lambda _: run_path)
    report_failure = Mock()
    lookup_cache = Mock()
    run_ocr = Mock()
    monkeypatch.setattr(application, "write_failed_run_metadata", report_failure)
    monkeypatch.setattr(application, "find_cached_final_pdf", lookup_cache)
    monkeypatch.setattr(application, "run_ocr2pdf_step", run_ocr)

    assert application.main() == 1

    reason = "Input file has an invalid PDF signature"
    report_failure.assert_called_once_with(
        run_path, application.summarize_app_config(config), [reason]
    )
    lookup_cache.assert_not_called()
    run_ocr.assert_not_called()
    assert f"Input PDF rejected: {reason}" in caplog.messages
    assert "private text" not in caplog.text


def test_no_cache_skips_lookup_and_changed_settings_skip_pdf_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = AppConfig(
        input_directory=tmp_path,
        output_directory=tmp_path / "output",
        no_cache=True,
    )
    calls = _patch_success(monkeypatch, tmp_path, config=config)
    monkeypatch.setattr(
        application,
        "find_cached_final_pdf",
        lambda *args: pytest.fail("cache lookup should be skipped"),
    )
    monkeypatch.setattr(application, "hash_final_pdf_cache_settings", lambda _: b"changed")

    assert application.main() == 0
    assert not calls["stored"]


def test_pdf_cache_store_failure_does_not_fail_completed_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_success(monkeypatch, tmp_path)
    monkeypatch.setattr(
        application,
        "store_final_pdf",
        lambda *args: (_ for _ in ()).throw(RuntimeError("database cache offline")),
    )

    assert application.main() == 0


@pytest.mark.parametrize(
    ("step", "error", "expected"),
    [
        ("ocr", psycopg2.OperationalError("offline"), 1),
        ("ocr", LlmOcrResponseError("bad OCR"), 1),
        ("ocr", None, 1),
        ("translation", psycopg2.OperationalError("offline"), 1),
        ("translation", TranslationRequestError("provider down"), 1),
        ("translation", RuntimeError("unexpected"), 1),
        ("render", psycopg2.OperationalError("offline"), 1),
        ("render", Text2PdfError("bad layout", phase="render", error_type="ValueError", page=1, model="m", stack=()), 1),
        ("render", RuntimeError("unexpected"), 1),
    ],
)
def test_pipeline_step_failures_return_nonzero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    error: Exception | None,
    expected: int,
) -> None:
    _patch_success(monkeypatch, tmp_path)
    if step == "ocr":
        if error is None:
            monkeypatch.setattr(application, "run_ocr2pdf_step", lambda *args, **kwargs: _ocr_metadata(success=False))
        else:
            monkeypatch.setattr(
                application,
                "run_ocr2pdf_step",
                lambda *args, **kwargs: (_ for _ in ()).throw(error),
            )
    elif step == "translation":
        monkeypatch.setattr(
            application,
            "run_translate_step",
            lambda *args, **kwargs: (_ for _ in ()).throw(error),
        )
    else:
        monkeypatch.setattr(
            application,
            "run_text2pdf_step",
            lambda *args, **kwargs: (_ for _ in ()).throw(error),
        )

    assert application.main() == expected


def test_configuration_failure_and_top_level_exception_are_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(application, "load_app_config", lambda: (_ for _ in ()).throw(AppConfigError("invalid")))
    assert application._run_application() == 1

    monkeypatch.setattr(application, "configure_logging", lambda: None)
    monkeypatch.setattr(application, "_run_application", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert application.main() == 1


def test_module_entry_point_exits_with_main_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = __import__("translate_pdf.shared.config.utils.app_config", fromlist=["load_app_config"])
    monkeypatch.setattr(module, "load_app_config", lambda: (_ for _ in ()).throw(AppConfigError("bad config")))

    with pytest.raises(SystemExit) as exit_error:
        runpy.run_module("translate_pdf.main", run_name="__main__")

    assert exit_error.value.code == 1
