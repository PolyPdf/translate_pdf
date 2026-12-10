"""Protocols for host-provided PostgreSQL connections and pools."""

from contextlib import AbstractContextManager
from typing import Protocol, runtime_checkable

from psycopg2.extensions import connection as PgConnection


@runtime_checkable
class ConnectionProvider(Protocol):
    """Loan one idle PostgreSQL connection for a short transaction."""

    def connection(self) -> AbstractContextManager[PgConnection]:
        """Borrow an idle connection and commit or roll back its transaction."""
        ...


@runtime_checkable
class Psycopg2ConnectionPool(Protocol):
    """The connection loan methods shared by psycopg2's connection pools."""

    def getconn(self) -> PgConnection:
        """Borrow one idle connection from the caller-owned pool."""
        ...

    def putconn(
        self,
        connection: PgConnection,
        key: str | None = None,
        close: bool = False,
    ) -> None:
        """Return a borrowed connection or discard it when ``close`` is true."""
        ...
