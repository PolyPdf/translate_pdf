from collections.abc import Sequence


def run_tests() -> int:
    """Run the test suite without collecting coverage."""
    return _run_pytest(("-q", "--no-cov"))


def run_tests_with_coverage() -> int:
    """Run the test suite and require full statement and branch coverage."""
    return _run_pytest(
        (
            "-q",
            "--cov=translate_pdf",
            "--cov-branch",
            "--cov-fail-under=100",
        )
    )


def _run_pytest(arguments: Sequence[str]) -> int:
    from pytest import main

    return main(list(arguments))
