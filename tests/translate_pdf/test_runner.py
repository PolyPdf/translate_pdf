from collections.abc import Sequence
from importlib import reload
from types import SimpleNamespace

import pytest

from translate_pdf import test_runner


def test_test_command_passes_pytest_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Sequence[str] | None] = []

    def fake_pytest_main(arguments: Sequence[str] | None = None) -> int:
        calls.append(arguments)
        return 7

    monkeypatch.setattr(pytest, "main", fake_pytest_main)
    reload(test_runner)

    assert test_runner.run_tests() == 7
    assert calls == [["-q", "--no-cov"]]


def test_coverage_command_runs_in_fresh_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], bool]] = []
    monkeypatch.setattr(
        test_runner,
        "run",
        lambda arguments, *, check: calls.append((arguments, check))
        or SimpleNamespace(returncode=7),
    )

    assert test_runner.run_tests_with_coverage() == 7
    assert calls == [
        (
            [
                test_runner.executable,
                "-m",
                "pytest",
                "-q",
                "--cov=translate_pdf",
                "--cov-branch",
                "--cov-fail-under=100",
            ],
            False,
        )
    ]
