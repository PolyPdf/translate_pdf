import logging
from collections.abc import Iterator
from contextlib import contextmanager
from threading import RLock

import pymupdf

_runtime_lock = RLock()
logger = logging.getLogger(__name__)


@contextmanager
def pdf_runtime() -> Iterator[None]:
    """Protect shared native runtime state independently of provider instances."""
    with _runtime_lock:
        try:
            pymupdf.set_messages(
                pylogging=True,
                pylogging_logger=logger,
                pylogging_level=logging.INFO,
            )
            yield
        except pymupdf.mupdf.FzErrorBase as error:
            raise RuntimeError("Native PDF extraction failed") from error
