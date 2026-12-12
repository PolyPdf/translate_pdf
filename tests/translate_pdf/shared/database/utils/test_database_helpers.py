from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Self

import psycopg2
import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.shared.config import database
from translate_pdf.shared.database.model.translation_key import TranslationKey
from translate_pdf.shared.database.utils import (
    document_repository,
    run_repository,
    text2pdf_repository,
    translation_repository,
)
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


class FakeCursor:
    def __init__(
        self,
        one: tuple[object, ...] | None = None,
        many: Sequence[tuple[object, ...]] = (),
        rowcount: int = 1,
    ) -> None:
        self.one = one
        self.many = many
        self.rowcount = rowcount
        self.calls: list[tuple[str, tuple[object, ...] | None]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        self.calls.append((query, params))

    def fetchone(self) -> tuple[object, ...] | None:
        return self.one

    def fetchall(self) -> Sequence[tuple[object, ...]]:
        return self.many


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor = cursor

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        return False

    def cursor(self) -> FakeCursor:
        return self._cursor


@contextmanager
def _connection(cursor: FakeCursor) -> Iterator[FakeConnection]:
    yield FakeConnection(cursor)


def _patch_repo(monkeypatch: pytest.MonkeyPatch, module: object, cursor: FakeCursor) -> None:
    monkeypatch.setattr(module, "open_connection", lambda: _connection(cursor))


def test_database_config_and_connection_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_DB", "db")
    monkeypatch.setenv("APP_USER", "user")
    monkeypatch.setenv("APP_PASSWORD", "password")
    monkeypatch.delenv("DB_PORT", raising=False)
    config = database.DatabaseConfig.from_env()
    assert config.port == 5432
    assert config.database == "db"
    connect_kwargs: dict[str, object] = {}
    sentinel = object()
    monkeypatch.setattr(
        database.psycopg2,
        "connect",
        lambda **kwargs: connect_kwargs.update(kwargs) or sentinel,
    )
    assert config.connect() is sentinel
    assert connect_kwargs == {
        "host": "localhost",
        "port": 5432,
        "dbname": "db",
        "user": "user",
        "password": "password",
        "sslmode": "disable",
        "sslrootcert": None,
        "sslcert": None,
        "sslkey": None,
        "connect_timeout": 10,
        "application_name": None,
    }
    for name in ("POSTGRES_DB", "APP_USER", "APP_PASSWORD"):
        monkeypatch.delenv(name)
        with pytest.raises(RuntimeError):
            database._required_env(name)
        monkeypatch.setenv(name, "value")
    monkeypatch.setenv("DB_PORT", "bad")
    with pytest.raises(RuntimeError, match="integer"):
        database._read_port()
    for value in ("0", "65536"):
        monkeypatch.setenv("DB_PORT", value)
        with pytest.raises(RuntimeError, match="between"):
            database._read_port()
    monkeypatch.setenv("DB_PORT", "5433")
    assert database._read_port() == 5433

    retry_calls = 0

    def retrying_connect(self: database.DatabaseConfig) -> object:
        nonlocal retry_calls
        retry_calls += 1
        if retry_calls == 1:
            raise psycopg2.OperationalError("retry")
        return sentinel

    monkeypatch.setattr(database.DatabaseConfig, "from_env", classmethod(lambda cls: config))
    monkeypatch.setattr(database.DatabaseConfig, "connect", retrying_connect)
    monkeypatch.setattr(database, "DATABASE_CONNECTION_MAX_RETRIES", 1)
    monkeypatch.setattr(database, "sleep", lambda seconds: None)
    assert database.get_connection() is sentinel
    monkeypatch.setattr(database, "DATABASE_CONNECTION_MAX_RETRIES", 0)
    def failing_connect(self: database.DatabaseConfig) -> object:
        raise psycopg2.OperationalError("fail")

    monkeypatch.setattr(database.DatabaseConfig, "connect", failing_connect)
    with pytest.raises(psycopg2.OperationalError):
        database.get_connection()


def test_open_connection_closes_on_success_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Connection:
        closed = False

        def __enter__(self) -> Self:
            return self

        def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
            return False

        def close(self) -> None:
            self.closed = True

    connection = Connection()
    monkeypatch.setattr(database, "get_connection", lambda: connection)
    with database.open_connection() as yielded:
        assert yielded is connection
    assert connection.closed
    connection.closed = False
    with pytest.raises(RuntimeError), database.open_connection():
        raise RuntimeError("failure")
    assert connection.closed


def test_run_repository_success_missing_and_step_rows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cursor = FakeCursor(one=(7,))
    _patch_repo(monkeypatch, run_repository, cursor)
    assert run_repository.create_processing_run(2, tmp_path, {"x": "é"}) == 7
    assert run_repository.create_processing_run
    assert chr(233) in str(cursor.calls[-1][1])
    cursor.one = None
    with pytest.raises(RuntimeError):
        run_repository.create_processing_run(2, tmp_path)
    cursor.one = ("run/path",)
    assert run_repository.get_processing_run_path(7) == Path("run/path")
    cursor.one = None
    with pytest.raises(ValueError):
        run_repository.get_processing_run_path(7)
    cursor.one = (None,)
    with pytest.raises(ValueError, match="path is not available"):
        run_repository.get_processing_run_path(7)
    cursor.one = ({"model": "m"},)
    assert run_repository.get_processing_run_app_config(7) == {"model": "m"}
    cursor.one = (None,)
    with pytest.raises(ValueError, match="source path is not available"):
        run_repository.get_processing_run_document_path(7)
    with pytest.raises(ValueError):
        run_repository.get_processing_run_app_config(7)
    cursor.one = ("doc.pdf",)
    assert run_repository.get_processing_run_document_path(7) == Path("doc.pdf")
    cursor.one = None
    with pytest.raises(ValueError):
        run_repository.get_processing_run_document_path(7)
    run_repository.save_processing_run_step(7, "ocr", True, "OK", [], [])
    assert "{}" not in str(cursor.calls[-1][1])
    run_repository.save_processing_run_step(7, "translation", False, "FAILED", ["x"], ["a"], result={"ok": True})
    cursor.one = ({"result": True},)
    cursor.one = ([1],)
    assert run_repository.get_processing_run_step_result(7, "ocr") == [1]
    cursor.one = None
    with pytest.raises(ValueError):
        run_repository.get_processing_run_step_result(7, "ocr")
    cursor.one = (None,)
    with pytest.raises(ValueError):
        run_repository.get_processing_run_step_result(7, "ocr")
    cursor.many = [
        ("ocr", 1, 0, None, True, "OK", [], ["a"], empty_token_usage()),
        ("translation", None, None, 3, False, "FAILED", ["error"], [], None),
    ]
    steps = run_repository.get_processing_run_steps(7)
    assert steps[0]["durationSeconds"] == 1
    assert "durationSeconds" not in steps[1]
    assert steps[1]["translatedPages"] == 3
    assert run_repository._as_text_list([]) == []
    for value in (None, [1]):
        with pytest.raises(TypeError):
            run_repository._as_text_list(value)


def test_text2pdf_repository_cached_and_persist_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = FakeCursor(one=None)
    _patch_repo(monkeypatch, text2pdf_repository, cursor)
    assert text2pdf_repository.get_cached_pdf("aa") is None
    cursor.one = (b"pdf", bytearray(b"hash"), "2")
    cached = text2pdf_repository.get_cached_pdf("aa")
    assert cached is not None
    assert cached.content == b"pdf"
    assert cached.page_count == 2
    text2pdf_repository.save_cached_pdf("aa", 1, {"s": "é"}, b"%PDF-1.7", 1)
    assert "\\u00e9" in str(cursor.calls[-1][1][2])
    text2pdf_repository.save_text2pdf_page_plan(1, 2, {"span": "é"})
    assert chr(233) in str(cursor.calls[-1][1])


def test_translation_repository_success_and_invalid_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    page = TranslatedPageMetadata(
        1,
        [TranslatedTextMetadata(TextTranslationMetadata("src", "trad", "warning"), None, "8px", BoundingBox(0, 0, 1, 1))],
    )
    key = TranslationKey(1, 2, "en", b"source", b"provider", "model", "prompt")
    cursor = FakeCursor(one=(3,))
    _patch_repo(monkeypatch, translation_repository, cursor)
    assert len(
        translation_repository.hash_translation_source(
            PageMetadata(1, [TextMetadata("text", None, "8px", BoundingBox(0, 0, 1, 1))])
        )
    ) == 32
    assert translation_repository.get_target_language_id("fr") == 3
    cursor.one = None
    with pytest.raises(ValueError):
        translation_repository.get_target_language_id("fr")
    cursor.many = [(1, 1, "COMPLETED", "PASSED")]
    sources = translation_repository.get_translation_page_sources(1)
    assert sources[1].page_number == 1
    cursor.one = None
    assert translation_repository.get_completed_translation(key) is None
    cursor.one = (1, 2, 3, "en", b"source", "model", "prompt", "trad", [{"index": 0, "translation": "trad", "warning": None}], None, "COMPLETED", 1, None, None, None, datetime.now(), datetime.now(), b"provider")
    assert translation_repository.get_completed_translation(key) is not None
    cursor.one = (1, 2, 3, "en", b"source", "model", "prompt", "trad", "invalid", None, "COMPLETED", 1, None, None, None, datetime.now(), datetime.now(), b"provider")
    assert translation_repository.get_completed_translation(key) is None
    translation_repository.begin_translation(key)
    translation_repository.save_translation(key, page)
    translation_repository.fail_translation(key, "x" * 2000)
    assert len(cursor.calls[-1][1][0]) == 1000
    cursor.rowcount = 0
    with pytest.raises(RuntimeError):
        translation_repository.save_translation(key, page)
    assert translation_repository._key_values(key)[0] == 1
    for value in (None, [None], [{"index": True}], [{"index": 0, "translation": 1}], [{"index": 0, "translation": "x", "warning": 1}]):
        assert translation_repository._parse_span_translations(value) is None
    assert translation_repository._parse_span_translations([]) == []


def test_document_repository_parsers_cover_font_types_and_memoryview() -> None:
    page_value = {
        "page": 1,
        "text": [
            {
                "text": "hello",
                "fontFamily": None,
                "fontSize": "10px",
                "boundingBox": {"x": 1, "y": 2, "width": 3, "height": 4},
            }
        ],
    }
    assert document_repository._page_metadata_from_json(page_value).text[0].text == "hello"
    malformed_font = {
        "page": 1,
        "text": [
            {
                **page_value["text"][0],
                "fontFamily": 1,
            }
        ],
    }
    with pytest.raises(TypeError, match="font metadata"):
        document_repository._page_metadata_from_json(malformed_font)
    assert document_repository._as_bytes(memoryview(b"digest")) == b"digest"
