import logging
import sys
from threading import Lock

from ..model.constant import APPLICATION_LOGGER_NAME, LOG_DATE_FORMAT, LOG_FORMAT

_configuration_lock = Lock()
_logging_configured = False


def configure_logging() -> None:
    global _logging_configured

    with _configuration_lock:
        if _logging_configured:
            return

        application_logger = logging.getLogger(APPLICATION_LOGGER_NAME)
        application_logger.setLevel(logging.INFO)
        application_logger.propagate = False

        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.NOTSET)
        console_handler.setFormatter(
            logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
        )
        application_logger.addHandler(console_handler)
        _logging_configured = True
