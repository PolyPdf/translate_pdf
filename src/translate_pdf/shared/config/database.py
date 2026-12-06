import logging
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from time import sleep

import psycopg2
from dotenv import dotenv_values
from psycopg2.extensions import connection as PgConnection

from .model.constant import (
    DATABASE_CONNECTION_MAX_RETRIES,
    DATABASE_CONNECTION_RETRY_DELAY_SECONDS,
    PROJECT_ROOT,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatabaseConfig:
    host: str
    port: int
    database: str
    user: str
    password: str

    @classmethod
    def from_env(cls) -> DatabaseConfig:
        file_values = dotenv_values(PROJECT_ROOT / ".env")
        settings = os.environ | {
            name: value for name, value in file_values.items() if value is not None
        }
        config = cls(
            host=settings.get("DB_HOST", "localhost"),
            port=_read_port(settings),
            database=_required_env("POSTGRES_DB", settings),
            user=_required_env("APP_USER", settings),
            password=_required_env("APP_PASSWORD", settings),
        )
        return config

    def connect(self) -> PgConnection:
        return psycopg2.connect(
            host=self.host,
            port=self.port,
            dbname=self.database,
            user=self.user,
            password=self.password,
        )


def get_connection() -> PgConnection:
    config = DatabaseConfig.from_env()
    max_attempts = DATABASE_CONNECTION_MAX_RETRIES + 1
    for attempt in range(1, max_attempts + 1):
        try:
            return config.connect()
        except psycopg2.OperationalError:
            if attempt == max_attempts:
                raise
            logger.warning(
                "Database connection failed; retrying in %s second(s) "
                "(attempt %s of %s).",
                DATABASE_CONNECTION_RETRY_DELAY_SECONDS,
                attempt,
                max_attempts,
            )
            sleep(DATABASE_CONNECTION_RETRY_DELAY_SECONDS)

    raise RuntimeError("Database connection retry loop ended unexpectedly")


@contextmanager
def open_connection() -> Iterator[PgConnection]:
    """Open a connection and commit on success, roll back on error."""
    connection = get_connection()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _required_env(name: str, settings: Mapping[str, str] = os.environ) -> str:
    value = settings.get(name)
    if value is None or value == "":
        raise RuntimeError(f"{name} is required")
    return value


def _read_port(settings: Mapping[str, str] = os.environ) -> int:
    value = settings.get("DB_PORT")
    if value is None or value == "":
        return 5432

    try:
        port = int(value)
    except ValueError as error:
        raise RuntimeError("DB_PORT must be an integer") from error

    if not 1 <= port <= 65535:
        raise RuntimeError("DB_PORT must be between 1 and 65535")
    return port
