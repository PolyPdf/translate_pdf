from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Self
from unittest.mock import MagicMock

import pytest
from psycopg2.errors import UndefinedTable

from translate_pdf.shared.database.utils import text2pdf_repository as repository


class Cursor:
    def __init__(self, rows: Sequence[tuple[object, ...] | None]) -> None:
        self.rows = iter(rows)
        self.calls: list[tuple[str, tuple[object, ...] | None]] = []
        self.execute_error: UndefinedTable | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        self.calls.append((query, params))
        if self.execute_error is not None:
            raise self.execute_error

    def fetchone(self) -> tuple[object, ...] | None:
        return next(self.rows, None)


class Connection:
    def __init__(self, cursor: Cursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def cursor(self) -> Cursor:
        return self._cursor


@contextmanager
def _connection(cursor: Cursor) -> Iterator[Connection]:
    yield Connection(cursor)


def _patch_connection(
    monkeypatch: pytest.MonkeyPatch, rows: Sequence[tuple[object, ...] | None]
) -> Cursor:
    cursor = Cursor(rows)
    monkeypatch.setattr(repository, "open_connection", lambda: _connection(cursor))
    return cursor


def test_get_cached_layout_returns_dict_and_handles_missing_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = _patch_connection(monkeypatch, [({"placements": []},)])

    assert repository.get_cached_text2pdf_layout(b"key") == {"placements": []}
    assert repository.get_cached_text2pdf_layout(b"missing") is None
    assert cursor.calls[0][1] == (b"key",)


@pytest.mark.parametrize("value", [None, [], {1: "bad"}])
def test_get_cached_layout_rejects_non_string_key_payloads(
    monkeypatch: pytest.MonkeyPatch, value: object
) -> None:
    _patch_connection(monkeypatch, [(value,)])

    assert repository.get_cached_text2pdf_layout(b"key") is None


def test_layout_cache_schema_errors_are_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = Cursor([])

    cursor.execute_error = UndefinedTable("missing table")
    monkeypatch.setattr(repository, "open_connection", lambda: _connection(cursor))

    with pytest.raises(RuntimeError, match="layout cache schema is missing"):
        repository.get_cached_text2pdf_layout(b"key")
    with pytest.raises(RuntimeError, match="layout cache schema is missing"):
        repository.save_cached_text2pdf_layout(b"key", {"placements": []})


def test_save_cached_layout_reads_back_the_persisted_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = _patch_connection(
        monkeypatch, [({"placements": [{"spanIds": [0]}]},)]
    )

    stored = repository.save_cached_text2pdf_layout(
        b"key", {"placements": [{"spanIds": [0]}]}
    )

    assert stored == {"placements": [{"spanIds": [0]}]}
    assert len(cursor.calls) == 2


def test_save_cached_layout_rejects_missing_or_invalid_readback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_connection(monkeypatch, [None])
    with pytest.raises(RuntimeError, match="was not found"):
        repository.save_cached_text2pdf_layout(b"key", {"placements": []})

    _patch_connection(monkeypatch, [([],)])
    with pytest.raises(TypeError, match="entry is invalid"):
        repository.save_cached_text2pdf_layout(b"key", {"placements": []})


def test_save_cached_pdf_and_page_plan_issue_upserts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = MagicMock()
    cursor = MagicMock()
    connection.__enter__.return_value = connection
    connection.cursor.return_value = cursor
    cursor.__enter__.return_value = cursor
    monkeypatch.setattr(repository, "open_connection", lambda: connection)

    repository.save_cached_pdf("00ff", 4, {"font": "Noto"}, b"pdf", 2)
    repository.save_text2pdf_page_plan(4, 1, {"mode": "visual"})

    assert cursor.execute.call_count == 2
