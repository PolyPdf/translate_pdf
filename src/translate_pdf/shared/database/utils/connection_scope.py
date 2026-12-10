"""Context-local connection-provider scope used by database helpers."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

from ..model.connection_provider import ConnectionProvider

_active_provider: ContextVar[ConnectionProvider | None] = ContextVar(
    "translate_pdf_connection_provider", default=None
)


def current_connection_provider() -> ConnectionProvider | None:
    """Return the provider active in the current execution context, if any."""
    return _active_provider.get()


@contextmanager
def use_connection_provider(provider: ConnectionProvider) -> Iterator[None]:
    """Use a host-provided connection provider until the context exits."""
    token: Token[ConnectionProvider | None] = _active_provider.set(provider)
    try:
        yield
    finally:
        _active_provider.reset(token)
