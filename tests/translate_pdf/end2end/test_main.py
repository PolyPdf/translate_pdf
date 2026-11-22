import runpy
from pathlib import Path

import pytest

from translate_pdf.end2end import __main__ as command
from translate_pdf.end2end import runner
from translate_pdf.end2end.model.constant import PROJECT_ROOT
from translate_pdf.end2end.model.setup_error import End2EndSetupError
from translate_pdf.end2end.utils import dev_mode
from translate_pdf.shared.config.model.app_config import AppConfig
from translate_pdf.shared.config.utils import app_config as config_utils
from translate_pdf.shared.logging.utils import logging_config


def _clear_e2e_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "E2E_APP_CONFIG",
        "E2E_JUDGE_MODEL",
        "E2E_JUDGE_API_BASE",
        "E2E_JUDGE_API_KEY",
        "E2E_BASELINE_SUITE_ID",
        "E2E_MANIFEST",
        "E2E_CASES",
        "E2E_RESULTS_DIRECTORY",
        "E2E_REPETITIONS",
        "E2E_MINIMUM_SCORE",
        "E2E_MAXIMUM_DROP",
        "E2E_FILE",
    ):
        monkeypatch.delenv(name, raising=False)


def test_main_uses_defaults_and_returns_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_e2e_environment(monkeypatch)
    loaded: list[Path] = []
    suite_calls: list[tuple[AppConfig, dict[str, object]]] = []
    monkeypatch.setattr(command, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: None)
    monkeypatch.setattr(command, "load_app_config", lambda path: (loaded.append(path), AppConfig())[1])
    monkeypatch.setattr(runner, "run_suite", lambda config, **kwargs: (suite_calls.append((config, kwargs)), {"passed": True})[1])
    assert command.main() == 0
    assert loaded == [PROJECT_ROOT / "app-config.yml"]
    assert suite_calls == [(suite_calls[0][0], {})]


def test_main_applies_explicit_environment_overrides_and_returns_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_e2e_environment(monkeypatch)
    config_path = Path("alternate.yml")
    monkeypatch.setenv("E2E_APP_CONFIG", str(config_path))
    loaded: list[Path] = []
    suite_calls: list[tuple[AppConfig, dict[str, object]]] = []
    monkeypatch.setattr(command, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: None)
    monkeypatch.setattr(command, "load_app_config", lambda path: (loaded.append(path), AppConfig())[1])
    monkeypatch.setattr(runner, "run_suite", lambda config, **kwargs: (suite_calls.append((config, kwargs)), {"passed": False})[1])
    assert command.main() == 1
    assert loaded == [config_path]
    assert len(suite_calls) == 1
    assert suite_calls[0][1] == {}


def test_main_returns_setup_error_status(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_e2e_environment(monkeypatch)
    monkeypatch.setattr(command, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: (_ for _ in ()).throw(End2EndSetupError("disabled")))
    assert command.main() == 2


@pytest.mark.parametrize("failure_site", ["config", "second-dev-check", "runner"])
def test_main_returns_infrastructure_error_status(
    monkeypatch: pytest.MonkeyPatch, failure_site: str
) -> None:
    _clear_e2e_environment(monkeypatch)
    monkeypatch.setattr(command, "configure_logging", lambda: None)
    checks = 0

    def check_dev_mode() -> None:
        nonlocal checks
        checks += 1
        if failure_site == "second-dev-check" and checks == 2:
            raise End2EndSetupError("disabled after config")

    monkeypatch.setattr(command, "require_dev_mode", check_dev_mode)
    if failure_site == "config":
        monkeypatch.setattr(command, "load_app_config", lambda path: (_ for _ in ()).throw(OSError("failed")))
    else:
        monkeypatch.setattr(command, "load_app_config", lambda path: AppConfig())
    if failure_site == "runner":
        monkeypatch.setattr(runner, "run_suite", lambda config, **kwargs: pytest.fail("run_suite must not execute"))
        monkeypatch.setattr(runner, "run_suite", lambda config, **kwargs: (_ for _ in ()).throw(ValueError("failed")))
    assert command.main() == 2


def test_module_entrypoint_executes_main_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_e2e_environment(monkeypatch)
    monkeypatch.setattr(dev_mode, "require_dev_mode", lambda: None)
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(config_utils, "load_app_config", lambda path: AppConfig())
    monkeypatch.setattr(runner, "run_suite", lambda config, **kwargs: {"passed": True})
    with pytest.raises(SystemExit) as result:
        runpy.run_module("translate_pdf.end2end.__main__", run_name="__main__")
    assert result.value.code == 0
