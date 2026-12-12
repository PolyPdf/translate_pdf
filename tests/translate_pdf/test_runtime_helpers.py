import logging
import sys
from pathlib import Path

import pytest

from translate_pdf.ocr2pdf.model.metadata import PageMetadata
from translate_pdf.ocr2pdf.utils import pdf_runtime
from translate_pdf.ocr2pdf.utils.step_report import write_step_reports
from translate_pdf.shared.config import database
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.file_context.model.file_context import FileContext
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.shared.logging.model.constant import APPLICATION_LOGGER_NAME
from translate_pdf.shared.logging.utils import logging_config
from translate_pdf.shared.output.utils import output
from translate_pdf.shared.write_run_metadata.utils import run_metadata
from translate_pdf.text2pdf.utils.step_report import write_text2pdf_step_report
from translate_pdf.translate.utils.step_report import write_translation_step_report


def test_file_context_and_document_type_paths(tmp_path: Path) -> None:
    defaults = FileContext.from_name("sample")
    assert defaults.input_file_path.name == "sample.pdf"
    custom = FileContext.from_name("doc", tmp_path / "in.pdf", tmp_path / "out")
    assert custom.input_file_path == tmp_path / "in.pdf"
    assert custom.output_path == tmp_path / "out"
    assert DocumentType.MANGA.uses_visual_layout


def test_logging_configuration_reuses_and_replaces_file_handlers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logger = logging.getLogger(APPLICATION_LOGGER_NAME)
    monkeypatch.setattr(logger, "handlers", [])
    monkeypatch.setattr(logging_config, "_logging_configured", False)
    monkeypatch.setattr(logging_config, "_file_handlers", {})
    try:
        logging_config.configure_logging()
        assert logging_config._logging_configured
        assert len(logger.handlers) == 1
        assert isinstance(
            logger.handlers[0].formatter,
            logging_config._RedactingExceptionFormatter,
        )
        first = tmp_path / "logs" / "one.log"
        logging_config.configure_logging(first)
        configured_handler = logging_config._file_handlers[first.resolve()]
        assert isinstance(
            configured_handler.formatter,
            logging_config._RedactingExceptionFormatter,
        )
        logging_config.configure_logging(first)
        assert logging_config._file_handlers[first.resolve()] is configured_handler
        second = tmp_path / "other" / "two.log"
        logging_config.configure_logging(second)
        assert first.resolve() not in logging_config._file_handlers
        assert second.resolve() in logging_config._file_handlers
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_exception_logging_redacts_messages_and_keeps_traceback() -> None:
    message = "private document text"
    try:
        raise ValueError(message)
    except ValueError:
        record = logging.LogRecord(
            "translate_pdf.test",
            logging.ERROR,
            __file__,
            1,
            "Processing failed",
            (),
            sys.exc_info(),
        )

    formatter = logging_config._RedactingExceptionFormatter("%(message)s")
    assert formatter.formatException((None, None, None)) == "Exception: (message redacted)"
    assert (
        formatter.formatException((ValueError, ValueError(message), None))
        == "ValueError: (message redacted)"
    )
    rendered = formatter.format(record)
    assert "private document text" not in rendered
    assert "Traceback (most recent call last)" in rendered
    assert "ValueError: (message redacted)" in rendered

    plain_record = logging.LogRecord(
        "translate_pdf.test", logging.INFO, __file__, 1, "No failure", (), None
    )
    assert formatter.format(plain_record) == "No failure"


@pytest.mark.parametrize("missing_directory", [False, True])
def test_run_metadata_variants_merge_steps_and_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing_directory: bool
) -> None:
    run_path = tmp_path / "missing" / "run" if missing_directory else tmp_path
    steps = [
        {
            "step": "ocr",
            "success": True,
            "status": "OK",
            "errorList": [],
            "artifacts": ["input.pdf", "ocr.json"],
            "tokenUsage": {"promptTokens": 2, "completionTokens": 3, "totalTokens": 5, "calls": 1, "reportedCalls": 1},
        },
        {
            "step": "translation",
            "success": False,
            "status": "ERROR",
            "errorList": ["failed"],
            "artifacts": ["ocr.json", "translation.json"],
            "tokenUsage": empty_token_usage(),
        },
    ]
    monkeypatch.setattr(run_metadata, "get_processing_run_path", lambda run_id: run_path)
    monkeypatch.setattr(run_metadata, "get_processing_run_steps", lambda run_id: steps)
    monkeypatch.setattr(run_metadata, "get_processing_run_app_config", lambda run_id: {"run": run_id})
    path = run_metadata.write_run_metadata(1)
    assert path.parent == run_path
    assert path.is_file()
    cached = run_metadata.write_cached_run_metadata(run_path, {"cached": True}, run_path / "cache.pdf")
    initial = run_metadata.write_initial_run_metadata(run_path, {})
    failed = run_metadata.write_failed_run_metadata(run_path, {}, ["error"])
    assert cached == initial == failed == path
    run_metadata._write_run_file(run_path, {}, [], success=True, status="OK", error_list=[], artifacts=[])


def test_output_paths_default_and_hash_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    default_path = tmp_path / "default-output"
    monkeypatch.setattr(output, "DEFAULT_OUTPUT_PATH", str(default_path))
    assert output.generate_output_path() == default_path
    source = tmp_path / "source.bin"
    source.write_bytes(b"original")
    assert output._sha256_file(source)


def test_database_retry_loop_and_empty_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PORT", "")
    assert database._read_port() == 5432
    monkeypatch.setattr(database, "DATABASE_CONNECTION_MAX_RETRIES", -1)
    monkeypatch.setattr(
        database.DatabaseConfig,
        "from_env",
        classmethod(lambda cls: database.DatabaseConfig("h", 5432, "d", "u", "p")),
    )
    with pytest.raises(RuntimeError, match="loop ended unexpectedly"):
        database.get_connection()


def test_pdf_runtime_context_and_native_error_conversion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf_runtime.pymupdf, "set_messages", lambda **kwargs: None)
    with pdf_runtime.pdf_runtime():
        pass

    class NativeError(Exception):
        pass

    monkeypatch.setattr(pdf_runtime.pymupdf.mupdf, "FzErrorBase", NativeError)
    with (
        pytest.raises(RuntimeError, match="Native PDF extraction") as failure,
        pdf_runtime.pdf_runtime(),
    ):
        raise NativeError("internal")
    assert isinstance(failure.value.__cause__, NativeError)


def test_step_report_helpers_persist_runs_and_write_optional_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_calls: list[tuple[object, ...]] = []
    run_calls: list[int] = []
    monkeypatch.setattr("translate_pdf.ocr2pdf.utils.step_report.save_processing_run_step", lambda *args, **kwargs: save_calls.append(args))
    monkeypatch.setattr("translate_pdf.ocr2pdf.utils.step_report.write_run_metadata", lambda run_id, **kwargs: run_calls.append(run_id) or tmp_path / "run.json")
    monkeypatch.setattr("translate_pdf.text2pdf.utils.step_report.save_processing_run_step", lambda *args, **kwargs: save_calls.append(args))
    monkeypatch.setattr("translate_pdf.text2pdf.utils.step_report.write_run_metadata", lambda run_id, **kwargs: run_calls.append(run_id) or tmp_path / "run.json")
    monkeypatch.setattr("translate_pdf.translate.utils.step_report.save_processing_run_step", lambda *args, **kwargs: save_calls.append(args))
    monkeypatch.setattr("translate_pdf.translate.utils.step_report.write_run_metadata", lambda run_id, **kwargs: run_calls.append(run_id) or tmp_path / "run.json")

    input_file = tmp_path / "source.pdf"
    input_file.write_bytes(b"source")
    output_file = tmp_path / "translated.pdf"
    output_file.write_bytes(b"output")
    metadata = write_step_reports(
        1, 2, input_file, output_file, [PageMetadata(1, [])], "mock", 1.0,
        False, True, "OK", [], empty_token_usage(), write_artifacts=False,
    )
    assert metadata.run_id == 1
    write_step_reports(
        1, 2, input_file, output_file, [], "mock", 1.0,
        True, False, "ERROR", ["error"], empty_token_usage(), write_artifacts=True,
    )

    write_text2pdf_step_report(
        1, output_file, 0.5, success=True, error_list=[], token_usage=empty_token_usage(), write_artifacts=False,
    )
    write_text2pdf_step_report(
        1, None, 0.5, success=False, error_list=["error"], token_usage=empty_token_usage(), write_artifacts=True,
    )
    write_text2pdf_step_report(
        1, output_file, 0.5, success=True, error_list=[], token_usage=empty_token_usage(), write_artifacts=True,
    )

    write_translation_step_report(
        1, output_file, 0.5, True, [], 0, 1,
        token_usage=empty_token_usage(), write_artifacts=False,
    )
    write_translation_step_report(
        1, output_file, 0.5, False, ["error"], 1, 0,
        token_usage=empty_token_usage(), write_artifacts=True,
    )
    assert len(save_calls) == 7
    assert len(run_calls) == 6
