from collections.abc import Sequence
from subprocess import run
from sys import executable


def run_tests() -> int:
    """Run the test suite without collecting coverage."""
    return _run_pytest(("-q", "--no-cov"))


def run_tests_with_coverage() -> int:
    """Run the test suite and require full statement and branch coverage."""
    result = run(
        [
            executable,
            "-m",
            "pytest",
            "-q",
            "--cov=translate_pdf",
            "--cov-branch",
            "--cov-fail-under=100",
        ],
        check=False,
    )
    return result.returncode


def _run_pytest(arguments: Sequence[str]) -> int:
    import pytest

    return pytest.main(list(arguments))
