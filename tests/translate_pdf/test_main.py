import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import psycopg2
import pytest

import translate_pdf as package
from translate_pdf import main as application
from translate_pdf.shared.config.database import DatabaseConfig
from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.database.utils.connection_scope import (
    current_connection_provider,
)
from translate_pdf.shared.logging.utils import logging_config
from translate_pdf.shared.pdf.model.pdf_validation_error import PdfValidationError


@pytest.mark.parametrize(
    ("run_end2end", "passed", "expected"),
    [(False, True, 0), (True, True, 0), (True, False, 1)],
)
def test_main_loads_dotenv_settings_and_runs_application(
    monkeypatch: pytest.MonkeyPatch, run_end2end: bool, passed: bool, expected: int
) -> None:
    monkeypatch.setattr(application, "RUN_END2END", run_end2end)
    settings = {
        "POSTGRES_DB": "db", "APP_USER": "user", "APP_PASSWORD": "secret",
        "API_KEY_LLM": "model-key",
    }
    database = DatabaseConfig("host", 5432, "db", "user", "secret")
    monkeypatch.setattr(application, "configure_logging", lambda: None)
    monkeypatch.setattr(application, "dotenv_values", lambda _: settings)
    monkeypatch.setattr(DatabaseConfig, "from_settings", lambda values: database)
    calls: list[tuple[DatabaseConfig, str | None]] = []
    monkeypatch.setattr(application, "_run_application", lambda db, key: calls.append((db, key)) or 0)
    sdk_config = application.SdkConfig(
        ocr=application.OCRConfig(max_workers=4),
        text2pdf=application.Text2PdfConfig(font_family="Roboto"),
        translation=application.TranslationProviderConfig(
            model="custom/model", api_key="model-key"
        ),
    )
    builder_keys: list[str | None] = []
    monkeypatch.setattr(
        application, "_build_sdk_config",
        lambda key: builder_keys.append(key) or sdk_config,
    )
    suites: list[AppConfig] = []

    def run_samples(config: AppConfig) -> dict[str, object]:
        assert current_connection_provider() is not None
        assert config.ocr_provider == sdk_config.ocr_provider
        assert config.ocr is sdk_config.ocr
        assert config.text2pdf is sdk_config.text2pdf
        assert config.translation_provider == sdk_config.translation_provider
        assert config.translation is sdk_config.translation
        suites.append(config)
        return {"passed": passed}

    monkeypatch.setattr("translate_pdf.end2end.runner.run_suite", run_samples)

    assert application.main() == expected
    assert calls == ([] if run_end2end else [(database, "model-key")])
    assert builder_keys == (["model-key"] if run_end2end else [])
    assert len(suites) == int(run_end2end)
    assert current_connection_provider() is None


def test_main_reports_database_setup_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(application, "configure_logging", lambda: None)
    monkeypatch.setattr(application, "dotenv_values", lambda _: {})

    assert application.main() == 1


def _patch_application_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cache_hit: bool = False,
    translation_error: Exception | None = None,
    cache_error: Exception | None = None,
    export_error: Exception | None = None,
) -> list[str]:
    calls: list[str] = []
    run_path = tmp_path / "run"
    run_path.mkdir()
    monkeypatch.setattr(application, "generate_run_path", lambda _: run_path)
    monkeypatch.setattr(application, "configure_logging", lambda *args: None)
    monkeypatch.setattr(
        application.FileContext,
        "from_name",
        lambda *args, **kwargs: SimpleNamespace(input_file_path=tmp_path / "input.pdf"),
    )
    monkeypatch.setattr(application, "_build_sdk_config", lambda key: object())
    monkeypatch.setattr(application, "_summarize_sdk_config", lambda config: {})
    monkeypatch.setattr(application, "write_initial_run_metadata", lambda *args: None)
    monkeypatch.setattr(application, "write_failed_run_metadata", lambda *args: calls.append("failed"))
    monkeypatch.setattr(application, "write_cached_run_metadata", lambda *args: calls.append("cached"))

    def build_cache(*args: object) -> str:
        if cache_error is not None:
            raise cache_error
        return "cache-key"

    class FakeSdk:
        def __init__(self, **kwargs: object) -> None:
            pass

        def translate(self, *args: object, **kwargs: object) -> SimpleNamespace:
            if translation_error is not None:
                raise translation_error
            return SimpleNamespace(content=b"%PDF-", page_count=1, cache_hit=cache_hit)

    monkeypatch.setattr(application, "build_final_pdf_cache_key", build_cache)
    monkeypatch.setattr(application, "TranslationSDK", FakeSdk)

    def export(*args: object) -> Path:
        if export_error is not None:
            raise export_error
        calls.append("exported")
        return tmp_path / "output.pdf"

    monkeypatch.setattr(application, "export_final_pdf", export)
    return calls


@pytest.mark.parametrize("cache_hit", [False, True])
def test_run_application_exports_and_reports_cache_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cache_hit: bool
) -> None:
    calls = _patch_application_run(monkeypatch, tmp_path, cache_hit=cache_hit)

    assert application._run_application(
        DatabaseConfig("host", 5432, "db", "user", "secret"), "key"
    ) == 0
    assert calls == (["exported", "cached"] if cache_hit else ["exported"])


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (PdfValidationError("bad PDF"), "failed"),
        (ValueError("bad cache"), "failed"),
        (psycopg2.OperationalError("offline"), "failed"),
    ],
)
def test_run_application_reports_cache_preparation_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    error: Exception,
    expected: str,
) -> None:
    calls = _patch_application_run(monkeypatch, tmp_path, cache_error=error)

    assert application._run_application(
        DatabaseConfig("host", 5432, "db", "user", "secret"), None
    ) == 1
    assert calls == [expected]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (psycopg2.OperationalError("connection refused"), "failed"),
        (RuntimeError("failure"), "failed"),
    ],
)
def test_run_application_handles_translation_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    error: Exception,
    expected: str,
) -> None:
    calls = _patch_application_run(monkeypatch, tmp_path, translation_error=error)

    assert application._run_application(
        DatabaseConfig("host", 5432, "db", "user", "secret"), None
    ) == 1
    assert calls == []


def test_run_application_handles_export_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _patch_application_run(monkeypatch, tmp_path, export_error=OSError("disk"))

    assert application._run_application(
        DatabaseConfig("host", 5432, "db", "user", "secret"), None
    ) == 1
    assert calls == []


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (psycopg2.OperationalError("password authentication failed"), "database credentials were rejected"),
        (psycopg2.OperationalError("could not translate host name"), "DB_HOST could not be resolved"),
        (psycopg2.OperationalError("name or service not known"), "DB_HOST could not be resolved"),
        (psycopg2.OperationalError("connection refused"), "the database refused the connection; check DB_HOST and DB_PORT"),
        (psycopg2.OperationalError("timeout expired"), "the database connection timed out; check network access and DB_PORT"),
        (psycopg2.OperationalError("TLS certificate error"), "TLS negotiation failed; check DB_SSLMODE and certificate settings"),
        (psycopg2.OperationalError("no pg_hba.conf entry"), "the database rejected this client address or TLS mode"),
        (psycopg2.OperationalError("other"), "check DB_HOST, DB_PORT, credentials, and TLS settings"),
    ],
)
def test_database_connection_failure_reasons(
    error: psycopg2.OperationalError, expected: str
) -> None:
    assert application._database_connection_failure_reason(error) == expected


def test_sdk_config_builder_and_public_summary() -> None:
    config = application._build_sdk_config("secret")
    summary = application._summarize_sdk_config(config)

    assert summary["document"]["name"] == application.DOCUMENT_NAME
    assert "secret" not in str(summary)
    assert application._build_sdk_config("").translation.api_key is None


def test_module_entrypoint_exits_after_configuration_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)

    def fail_settings(cls: type[DatabaseConfig], settings: object) -> DatabaseConfig:
        raise RuntimeError("missing database settings")

    monkeypatch.setattr(DatabaseConfig, "from_settings", classmethod(fail_settings))
    monkeypatch.delitem(sys.modules, "translate_pdf.main")
    monkeypatch.delattr(package, "main")
    with pytest.raises(SystemExit) as result:
        runpy.run_module("translate_pdf.main", run_name="__main__")
    assert result.value.code == 1
