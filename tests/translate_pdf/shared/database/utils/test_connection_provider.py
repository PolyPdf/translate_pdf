from typing import Self

import psycopg2
import pytest
from psycopg2.extensions import ISOLATION_LEVEL_READ_COMMITTED, STATUS_READY

from translate_pdf.shared.config.database import DatabaseConfig
from translate_pdf.shared.database.utils import connection_provider, connection_scope


class FakeConnection:
    closed = 0
    status = STATUS_READY
    autocommit = False
    isolation_level = ISOLATION_LEVEL_READ_COMMITTED

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def close(self) -> None:
        self.closed = 1


class FakePool:
    def __init__(self, connection: FakeConnection) -> None:
        self.connection_value = connection
        self.returned: list[tuple[object, bool]] = []

    def getconn(self) -> FakeConnection:
        return self.connection_value

    def putconn(self, connection: FakeConnection, *, close: bool = False) -> None:
        self.returned.append((connection, close))


def _database() -> DatabaseConfig:
    return DatabaseConfig("host", 5432, "db", "user", "secret")


def test_direct_provider_retries_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = FakeConnection()
    provider = connection_provider.PostgresConnectionProvider(_database())
    attempts = 0

    def connect() -> FakeConnection:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise psycopg2.OperationalError("retry")
        return connection

    monkeypatch.setattr(DatabaseConfig, "connect", lambda self: connect())
    monkeypatch.setattr(connection_provider, "sleep", lambda seconds: None)
    with provider.connection() as active:
        assert active is connection
    assert connection.closed == 1
    assert attempts == 2


def test_direct_provider_raises_after_retry_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = connection_provider.PostgresConnectionProvider(_database())
    monkeypatch.setattr(
        DatabaseConfig,
        "connect",
        lambda self: (_ for _ in ()).throw(psycopg2.OperationalError("offline")),
    )
    monkeypatch.setattr(connection_provider, "DATABASE_CONNECTION_MAX_RETRIES", 0)
    with pytest.raises(psycopg2.OperationalError):
        provider._connect()


def test_direct_provider_guards_empty_retry_range(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = connection_provider.PostgresConnectionProvider(_database())
    monkeypatch.setattr(connection_provider, "DATABASE_CONNECTION_MAX_RETRIES", -1)
    with pytest.raises(RuntimeError, match="retry loop ended"):
        provider._connect()


@pytest.mark.parametrize(
    ("attribute", "value", "message"),
    [
        ("closed", 1, "closed"),
        ("status", 0, "idle"),
        ("autocommit", True, "autocommit"),
        ("isolation_level", 2, "READ COMMITTED"),
    ],
)
def test_pool_rejects_bad_connection_and_discards_it(
    attribute: str, value: object, message: str
) -> None:
    connection = FakeConnection()
    setattr(connection, attribute, value)
    pool = FakePool(connection)
    provider = connection_provider.Psycopg2PoolConnectionProvider(pool)

    with pytest.raises(RuntimeError, match=message), provider.connection():
        pass
    assert pool.returned == [(connection, True)]


def test_pool_borrows_and_returns_valid_connection() -> None:
    connection = FakeConnection()
    pool = FakePool(connection)
    with connection_provider.Psycopg2PoolConnectionProvider(pool).connection() as active:
        assert active is connection
    assert pool.returned == [(connection, False)]


def test_provider_conversion_and_scope_reset() -> None:
    connection = FakeConnection()
    pool = FakePool(connection)
    provider = connection_provider.PostgresConnectionProvider(_database())
    assert isinstance(connection_provider.as_connection_provider(_database()), connection_provider.PostgresConnectionProvider)
    assert connection_provider.as_connection_provider(provider) is provider
    assert isinstance(connection_provider.as_connection_provider(pool), connection_provider.Psycopg2PoolConnectionProvider)
    with pytest.raises(TypeError):
        connection_provider.as_connection_provider(object())

    assert connection_scope.current_connection_provider() is None
    with connection_scope.use_connection_provider(provider):
        assert connection_scope.current_connection_provider() is provider
        with (
            pytest.raises(RuntimeError),
            connection_scope.use_connection_provider(
                connection_provider.Psycopg2PoolConnectionProvider(pool)
            ),
        ):
            raise RuntimeError("restore context")
        assert connection_scope.current_connection_provider() is provider
    assert connection_scope.current_connection_provider() is None
