from collections.abc import Callable, Sequence
from importlib import reload

import pytest

from translate_pdf import test_runner


@pytest.mark.parametrize(
    ("run", "expected_arguments"),
    [
        (test_runner.run_tests, ["-q", "--no-cov"]),
        (
            test_runner.run_tests_with_coverage,
            [
                "-q",
                "--cov=translate_pdf",
                "--cov-branch",
                "--cov-fail-under=100",
            ],
        ),
    ],
)
def test_test_commands_pass_their_pytest_options(
    monkeypatch: pytest.MonkeyPatch,
    run: Callable[[], int],
    expected_arguments: list[str],
) -> None:
    calls: list[Sequence[str] | None] = []

    def fake_pytest_main(arguments: Sequence[str] | None = None) -> int:
        calls.append(arguments)
        return 7

    monkeypatch.setattr(pytest, "main", fake_pytest_main)
    reload(test_runner)

    assert run() == 7
    assert calls == [expected_arguments]
