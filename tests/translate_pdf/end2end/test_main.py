import runpy
import sys

import pytest

import translate_pdf.end2end as package
from translate_pdf.end2end import __main__ as command
from translate_pdf.end2end import runner
from translate_pdf.end2end.utils import dev_mode
from translate_pdf.shared.logging.utils import logging_config


def test_main_runs_suite_and_returns_report_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "run_suite", lambda config: {"passed": True})

    assert command.main() == 0


def test_main_returns_failure_for_failed_suite(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "run_suite", lambda config: {"passed": False})

    assert command.main() == 1


def test_main_reports_setup_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: (_ for _ in ()).throw(dev_mode.End2EndSetupError("disabled")))

    assert command.main() == 2


def test_main_reports_unexpected_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(command, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "run_suite", lambda config: (_ for _ in ()).throw(ValueError("bad")))

    assert command.main() == 2


def test_module_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEV_MODE", "true")
    monkeypatch.setattr(logging_config, "configure_logging", lambda: None)
    monkeypatch.setattr(dev_mode, "require_dev_mode", lambda: None)
    monkeypatch.setattr(runner, "run_suite", lambda config: {"passed": True})
    sys.modules.pop("translate_pdf.end2end.__main__", None)
    delattr(package, "__main__")

    with pytest.raises(SystemExit) as result:
        runpy.run_module("translate_pdf.end2end.__main__", run_name="__main__")
    assert result.value.code == 0
