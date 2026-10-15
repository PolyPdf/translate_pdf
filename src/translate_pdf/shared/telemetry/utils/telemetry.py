import logging

from opentelemetry._logs import set_logger_provider  # type: ignore[import-not-found]
from opentelemetry.sdk._logs import (  # type: ignore[import-not-found]
    LoggerProvider,
    LoggingHandler,
    ReadableLogRecord,
)
from opentelemetry.sdk._logs.export import (  # type: ignore[import-not-found]
    ConsoleLogRecordExporter,
    SimpleLogRecordProcessor,
)
from opentelemetry.sdk.resources import Resource  # type: ignore[import-not-found]

from ..model.constant import TelemetryConfig

_telemetry_configured = False


def _format_log_record(record: ReadableLogRecord) -> str:
    severity = record.log_record.severity_text or "INFO"
    body = record.log_record.body
    if isinstance(body, bytes):
        body = body.decode("utf-8", errors="replace")
    return f"[{severity}] {body}\n"


def configure_telemetry() -> None:
    global _telemetry_configured

    if _telemetry_configured:
        return

    resource = Resource.create(
        {
            "service.name": TelemetryConfig.SERVICE_NAME,
            "service.version": TelemetryConfig.SERVICE_VERSION,
        }
    )
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        SimpleLogRecordProcessor(
            ConsoleLogRecordExporter(formatter=_format_log_record)
        )
    )
    set_logger_provider(logger_provider)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(
        LoggingHandler(level=logging.NOTSET, logger_provider=logger_provider)
    )
    _telemetry_configured = True
