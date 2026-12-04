from collections.abc import Iterator
from typing import Self

import pytest
from psycopg2.errors import UndefinedColumn, UndefinedTable

from translate_pdf.end2end.model.setup_error import End2EndSetupError
from translate_pdf.end2end.utils import repository
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf

from .helpers import make_attempt, make_case


class FakeCursor:
    def __init__(
        self,
        rows: list[tuple[object, ...] | None] | None = None,
        *,
        rowcount: int = 1,
        failure: Exception | None = None,
    ) -> None:
        self.rows = rows or []
        self.rowcount = rowcount
        self.failure = failure
        self.executed: list[tuple[str, tuple[object, ...] | None]] = []
        self.itersize = 0
        self.name: str | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, statement: str, values: tuple[object, ...] | None = None) -> None:
        self.executed.append((statement, values))
        if self.failure is not None:
            raise self.failure

    def fetchone(self) -> tuple[object, ...] | None:
        return self.rows.pop(0) if self.rows else None

    def __iter__(self) -> Iterator[tuple[object, ...]]:
        return iter(row for row in self.rows if row is not None)


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.value = cursor

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def cursor(self, name: str | None = None) -> FakeCursor:
        self.value.name = name
        return self.value


def install_cursor(monkeypatch: pytest.MonkeyPatch, cursor: FakeCursor) -> None:
    monkeypatch.setattr(repository, "open_connection", lambda: FakeConnection(cursor))


def test_schema_verification_succeeds_and_wraps_missing_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = FakeCursor()
    install_cursor(monkeypatch, cursor)
    repository.verify_benchmark_schema()
    assert "LIMIT 0" in cursor.executed[0][0]
    for error in (UndefinedTable("missing"), UndefinedColumn("missing")):
        install_cursor(monkeypatch, FakeCursor(failure=error))
        with pytest.raises(End2EndSetupError, match="schema is missing"):
            repository.verify_benchmark_schema()


def test_register_case_insert_conflict_and_missing_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    case = make_case(tmp_path)
    cursor = FakeCursor(rows=[(41,)])
    install_cursor(monkeypatch, cursor)
    assert repository.register_case(case, b"pdf") == 41
    assert "ON CONFLICT" in cursor.executed[0][0]

    cursor = FakeCursor(rows=[None, (42,)])
    install_cursor(monkeypatch, cursor)
    assert repository.register_case(case, b"pdf") == 42
    assert len(cursor.executed) == 2
    insert_values = cursor.executed[0][1]
    assert insert_values is not None
    assert len(insert_values[1]) == 32

    install_cursor(monkeypatch, FakeCursor())
    with pytest.raises(RuntimeError, match="Could not register"):
        repository.register_case(case, b"pdf")


@pytest.mark.parametrize(
    ("function", "arguments", "query_fragment"),
    [
        (repository.create_suite, ("revision", True, {"cases": []}), "INSERT INTO end2end_suites"),
        (repository.create_attempt, (8, 9, 1), "INSERT INTO end2end_attempts"),
    ],
)
def test_database_insert_helpers_return_ids_and_error_on_missing_rows(
    monkeypatch: pytest.MonkeyPatch,
    function,
    arguments: tuple[object, ...],
    query_fragment: str,
) -> None:
    cursor = FakeCursor(rows=[(18,)])
    install_cursor(monkeypatch, cursor)
    assert function(*arguments) == 18
    assert query_fragment in cursor.executed[0][0]
    install_cursor(monkeypatch, FakeCursor())
    with pytest.raises(RuntimeError):
        function(*arguments)


def test_update_helpers_persist_run_result_suite_and_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = FakeCursor()
    install_cursor(monkeypatch, cursor)
    repository.link_run(4, 6)
    repository.save_pdf(4, b"pdf bytes")
    repository.finish_attempt(make_attempt(attempt_id=4))
    repository.finish_suite(2, "PASSED", {"passed": True})
    repository.save_suite_comparison(2, RenderedPdf(b"comparison", 3))
    assert len(cursor.executed) == 5
    assert cursor.executed[1][1] == (b"pdf bytes", 4)
    cursor.rowcount = 0
    with pytest.raises(ValueError, match="not registered"):
        repository.save_suite_comparison(2, RenderedPdf(b"comparison", 3))


def test_load_comparison_entries_handles_optional_and_populated_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    populated = {
        "quality_score": 98,
        "pdf_score": 96.5,
        "passed": True,
        "ocr_score": 99,
        "judge_confidence": 90,
        "pipeline_seconds": 2,
        "pipeline_tokens": {"totalTokens": 77},
    }
    rows = [
        ("case-a", 1, b"original", b"translated", populated),
        ("case-b", 2, b"source", None, None),
        ("case-c", 3, b"source", b"output", {"pipeline_seconds": "slow", "pipeline_tokens": {"totalTokens": "bad"}}),
    ]
    cursor = FakeCursor(rows=rows)
    install_cursor(monkeypatch, cursor)
    entries = list(repository.load_comparison_entries(7))
    assert cursor.name == "end2end_comparison"
    assert cursor.itersize == 1
    assert entries[0].quality_score == 98
    assert entries[0].tokens == 77
    assert entries[0].passed is True
    assert entries[1].translated_pdf is None
    assert entries[1].quality_score is None
    assert entries[2].seconds is None
    assert entries[2].tokens is None

    install_cursor(monkeypatch, FakeCursor(rows=[("case", 1, b"source", None, [])]))
    with pytest.raises(TypeError, match="JSON object"):
        list(repository.load_comparison_entries(1))
    install_cursor(monkeypatch, FakeCursor(rows=[("case", 1, b"source", None, {"pipeline_tokens": []})]))
    with pytest.raises(TypeError, match="JSON object"):
        list(repository.load_comparison_entries(1))


@pytest.mark.parametrize("value", [True, "98"])
def test_comparison_score_rejects_non_numbers(value: object) -> None:
    with pytest.raises(TypeError, match="numeric"):
        repository._comparison_score(value)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, 101])
def test_comparison_score_rejects_non_finite_and_out_of_range(value: float) -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        repository._comparison_score(value)


def test_comparison_score_accepts_null_and_numbers() -> None:
    assert repository._comparison_score(None) is None
    assert repository._comparison_score(75) == 75.0


def test_load_baseline_requires_completed_compatible_suite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = {
        "case_ids": {"sample": 2},
        "scorer_version": "v1",
        "judge": None,
        "judge_prompt_version": "p1",
    }
    install_cursor(monkeypatch, FakeCursor(rows=[]))
    with pytest.raises(ValueError, match="completed"):
        repository.load_baseline(1, settings)
    install_cursor(monkeypatch, FakeCursor(rows=[("RUNNING", {}, {})]))
    with pytest.raises(ValueError, match="completed"):
        repository.load_baseline(1, settings)
    for key in settings:
        baseline_settings = settings | {key: "changed"}
        install_cursor(
            monkeypatch,
            FakeCursor(rows=[("PASSED", baseline_settings, {"cases": {}})]),
        )
        with pytest.raises(ValueError, match="incompatible"):
            repository.load_baseline(1, settings)
    install_cursor(monkeypatch, FakeCursor(rows=[("FAILED", settings, {"cases": {}})]))
    assert repository.load_baseline(1, settings) == {"cases": {}}
    install_cursor(monkeypatch, FakeCursor(rows=[("PASSED", [], {})]))
    with pytest.raises(TypeError, match="JSON object"):
        repository.load_baseline(1, settings)
