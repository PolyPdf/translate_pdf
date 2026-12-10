"""Adapt direct database settings and host-owned pools to the SDK protocol."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from time import sleep

import psycopg2
from psycopg2.extensions import (
    ISOLATION_LEVEL_READ_COMMITTED,
    STATUS_READY,
)
from psycopg2.extensions import (
    connection as PgConnection,
)

from ...config.database import DatabaseConfig
from ...config.model.constant import (
    DATABASE_CONNECTION_MAX_RETRIES,
    DATABASE_CONNECTION_RETRY_DELAY_SECONDS,
)
from ..model.connection_provider import ConnectionProvider, Psycopg2ConnectionPool

logger = logging.getLogger(__name__)


class PostgresConnectionProvider:
    """Create and close a PostgreSQL connection for each transaction."""

    def __init__(self, config: DatabaseConfig) -> None:
        """Retain the direct connection settings supplied by the host."""
        self._config = config

    @contextmanager
    def connection(self) -> Iterator[PgConnection]:
        """Open a connection, scope its transaction, and close it afterward."""
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _connect(self) -> PgConnection:
        """Connect with bounded retries for PostgreSQL availability errors."""
        max_attempts = DATABASE_CONNECTION_MAX_RETRIES + 1
        for attempt in range(1, max_attempts + 1):
            try:
                return self._config.connect()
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


class Psycopg2PoolConnectionProvider:
    """Borrow connections from a caller-owned psycopg2 pool."""

    def __init__(self, pool: Psycopg2ConnectionPool) -> None:
        """Wrap a connection pool whose lifecycle remains owned by the host."""
        self._pool = pool

    @contextmanager
    def connection(self) -> Iterator[PgConnection]:
        """Borrow, validate, transact with, and return a pooled connection."""
        connection = self._pool.getconn()
        reusable = False
        try:
            _validate_connection_loan(connection)
            reusable = True
            with connection:
                yield connection
        finally:
            self._pool.putconn(connection, close=not reusable or bool(connection.closed))


def _validate_connection_loan(connection: PgConnection) -> None:
    """Reject pooled connections that cannot safely enter an SDK transaction."""
    if connection.closed:
        raise RuntimeError("Connection provider returned a closed connection")
    if connection.status != STATUS_READY:
        raise RuntimeError("Connection provider must return an idle connection")
    if connection.autocommit:
        raise RuntimeError("Connection provider must disable autocommit")
    if connection.isolation_level not in (None, ISOLATION_LEVEL_READ_COMMITTED):
        raise RuntimeError("Connection provider must use READ COMMITTED isolation")


def as_connection_provider(
    database: DatabaseConfig | ConnectionProvider | Psycopg2ConnectionPool,
) -> ConnectionProvider:
    """Resolve direct credentials, a connection provider, or a psycopg2 pool."""
    if isinstance(database, DatabaseConfig):
        return PostgresConnectionProvider(database)
    if isinstance(database, ConnectionProvider):
        return database
    if isinstance(database, Psycopg2ConnectionPool):
        return Psycopg2PoolConnectionProvider(database)
    raise TypeError("database must be a DatabaseConfig or PostgreSQL connection pool")
