from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from translate_pdf.shared.config import database
from translate_pdf.shared.database.utils import connection_scope


class Provider:
    @contextmanager
    def connection(self) -> Iterator[object]:
        yield object()


def test_active_provider_scopes_database_connection() -> None:
    provider = Provider()
    with (
        connection_scope.use_connection_provider(provider),
        database.open_connection() as connection,
    ):
        assert connection is not None


@pytest.mark.parametrize(
    ("settings", "expected"),
    [({}, 10), ({"DB_CONNECT_TIMEOUT": ""}, 10), ({"DB_CONNECT_TIMEOUT": "8"}, 8)],
)
def test_connect_timeout_defaults_and_valid_value(settings: dict[str, str], expected: int) -> None:
    assert database._read_connect_timeout(settings) == expected


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"DB_CONNECT_TIMEOUT": "bad"}, "integer"),
        ({"DB_CONNECT_TIMEOUT": "0"}, "positive"),
    ],
)
def test_connect_timeout_rejects_bad_values(settings: dict[str, str], message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        database._read_connect_timeout(settings)


@pytest.mark.parametrize(
    "host", ["localhost", "127.0.0.1", "::1", "db.example.com"],
)
def test_database_sslmode_is_unset_by_default(host: str) -> None:
    settings = {
        "DB_HOST": host,
        "POSTGRES_DB": "db",
        "APP_USER": "user",
        "APP_PASSWORD": "password",
    }

    assert database.DatabaseConfig.from_settings(settings).sslmode is None


def test_database_sslmode_can_be_overridden() -> None:
    settings = {
        "DB_HOST": "db.example.com",
        "DB_SSLMODE": "require",
        "POSTGRES_DB": "db",
        "APP_USER": "user",
        "APP_PASSWORD": "password",
    }

    assert database.DatabaseConfig.from_settings(settings).sslmode == "require"
