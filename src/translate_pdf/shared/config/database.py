"""Typed PostgreSQL connection settings and connection helpers."""

import ipaddress
import logging
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import sleep

import psycopg2
from psycopg2.extensions import connection as PgConnection

from ..database.utils.connection_scope import current_connection_provider
from .model.constant import (
    DATABASE_CONNECTION_MAX_RETRIES,
    DATABASE_CONNECTION_RETRY_DELAY_SECONDS,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatabaseConfig:
    """Connection details supplied by an SDK host or local environment.

    Password fields are excluded from representations. SDK applications should
    construct this object from their secret manager rather than environment
    files.
    """

    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)
    sslmode: str | None = None
    sslrootcert: str | None = None
    sslcert: str | None = None
    sslkey: str | None = field(default=None, repr=False)
    connect_timeout: int = 10
    application_name: str | None = None

    @classmethod
    def from_env(cls) -> DatabaseConfig:
        """Build settings from process variables without loading an env file."""
        return cls.from_settings(os.environ)

    @classmethod
    def from_settings(cls, settings: Mapping[str, str]) -> DatabaseConfig:
        """Build connection settings from values supplied by the host."""
        return cls(
            host=settings.get("DB_HOST", "localhost"),
            port=_read_port(settings),
            database=_required_env("POSTGRES_DB", settings),
            user=_required_env("APP_USER", settings),
            password=_required_env("APP_PASSWORD", settings),
            sslmode=settings.get("DB_SSLMODE") or _default_sslmode(
                settings.get("DB_HOST", "localhost")
            ),
            sslrootcert=settings.get("DB_SSLROOTCERT"),
            sslcert=settings.get("DB_SSLCERT"),
            sslkey=settings.get("DB_SSLKEY"),
            connect_timeout=_read_connect_timeout(settings),
            application_name=settings.get("DB_APPLICATION_NAME"),
        )

    def connect(self) -> PgConnection:
        """Open a psycopg2 connection with the configured settings."""
        return psycopg2.connect(
            host=self.host,
            port=self.port,
            dbname=self.database,
            user=self.user,
            password=self.password,
            sslmode=self.sslmode or _default_sslmode(self.host),
            sslrootcert=self.sslrootcert,
            sslcert=self.sslcert,
            sslkey=self.sslkey,
            connect_timeout=self.connect_timeout,
            application_name=self.application_name,
        )


def get_connection() -> PgConnection:
    """Connect using environment-backed settings with bounded retries."""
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
    provider = current_connection_provider()
    if provider is not None:
        with provider.connection() as connection:
            yield connection
        return

    connection = get_connection()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _required_env(name: str, settings: Mapping[str, str] = os.environ) -> str:
    """Return a required environment setting or raise a setup error."""
    value = settings.get(name)
    if value is None or value == "":
        raise RuntimeError(f"{name} is required")
    return value


def _read_port(settings: Mapping[str, str] = os.environ) -> int:
    """Read and validate the optional PostgreSQL port setting."""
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


def _read_connect_timeout(settings: Mapping[str, str]) -> int:
    """Read and validate the optional connection timeout setting."""
    value = settings.get("DB_CONNECT_TIMEOUT")
    if value is None or value == "":
        return 10

    try:
        timeout = int(value)
    except ValueError as error:
        raise RuntimeError("DB_CONNECT_TIMEOUT must be an integer") from error

    if timeout < 1:
        raise RuntimeError("DB_CONNECT_TIMEOUT must be positive")
    return timeout


def _default_sslmode(host: str) -> str:
    """Use verified TLS remotely and allow plaintext only for loopback."""
    try:
        is_loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        is_loopback = host.casefold() == "localhost"
    return "disable" if is_loopback else "verify-full"
