import logging
import sys
from pathlib import Path
from threading import Lock

from ..model.constant import APPLICATION_LOGGER_NAME, LOG_DATE_FORMAT, LOG_FORMAT

_configuration_lock = Lock()
_logging_configured = False
_file_handlers: dict[Path, logging.FileHandler] = {}


def configure_logging(log_file: Path | None = None) -> None:
    global _logging_configured

    with _configuration_lock:
        application_logger = logging.getLogger(APPLICATION_LOGGER_NAME)
        if not _logging_configured:
            application_logger.setLevel(logging.INFO)
            application_logger.propagate = False

            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(logging.NOTSET)
            console_handler.setFormatter(
                logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
            )
            application_logger.addHandler(console_handler)
            _logging_configured = True

        if log_file is not None:
            normalized_log_file = log_file.resolve()
            for configured_path, file_handler in tuple(_file_handlers.items()):
                if configured_path != normalized_log_file:
                    application_logger.removeHandler(file_handler)
                    file_handler.close()
                    del _file_handlers[configured_path]
            if normalized_log_file not in _file_handlers:
                normalized_log_file.parent.mkdir(parents=True, exist_ok=True)
                file_handler = logging.FileHandler(
                    normalized_log_file, encoding="utf-8"
                )
                file_handler.setLevel(logging.NOTSET)
                file_handler.setFormatter(
                    logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
                )
                application_logger.addHandler(file_handler)
                _file_handlers[normalized_log_file] = file_handler
