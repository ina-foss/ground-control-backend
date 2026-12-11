"""Helper utilities for the MCP server."""

import importlib
import importlib.metadata
import json
import logging
import logging.config
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from opentelemetry import trace
from starlette.staticfiles import StaticFiles

# Use a local logger instead of importing from the main package
logger = logging.getLogger(__name__)

# Attributes of every LogRecord, plus the ones set by the formatters and by
# opentelemetry-instrumentation-logging: anything else came from `extra=`.
_RESERVED_LOG_ATTRIBUTES = frozenset(
    vars(logging.LogRecord("", logging.INFO, "", 0, "", None, None))
) | {
    "message",
    "asctime",
    "taskName",
    "otelTraceID",
    "otelSpanID",
    "otelTraceSampled",
    "otelServiceName",
}


def _log_trace_ids(record: logging.LogRecord) -> tuple[str | None, str | None]:
    """``(trace_id, span_id)`` of the record, or ``(None, None)`` outside a span.

    Read from the attributes set by LoggingInstrumentor, falling back to the
    active span when the instrumentation is not set up (tests, scripts).
    """
    trace_id = getattr(record, "otelTraceID", None)
    span_id = getattr(record, "otelSpanID", None)
    if trace_id and trace_id != "0":
        return trace_id, span_id
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None, None
    return (
        trace.format_trace_id(span_context.trace_id),
        trace.format_span_id(span_context.span_id),
    )


class JsonFormatter(logging.Formatter):
    """
    Format each log record as one JSON object per line, with the trace
    correlation fields Grafana uses to link Loki to Tempo.

    Built with `json.dumps`, so quotes and new lines in the message stay valid
    JSON. Fields passed through `extra=` (e.g. `user_email`) are added as is.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        trace_id, span_id = _log_trace_ids(record)
        if trace_id:
            payload["trace_id"] = trace_id
            payload["span_id"] = span_id
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)
        for key, value in record.__dict__.items():
            if key not in _RESERVED_LOG_ATTRIBUTES and not key.startswith("_"):
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging() -> None:
    """
    Configures logging for the application by either loading a configuration file or falling back
    to basic logging.

    :raises FileNotFoundError: If the logging configuration file is missing and not handled explicitly.
    """
    # Load logging configuration from file - path relative to the project root
    # (ina_ground_control/utils/ -> project root), next to pyproject.toml
    project_root = Path(__file__).resolve().parents[2]
    logging_conf_path = project_root / "logging.conf"

    if logging_conf_path.exists():
        logging.config.fileConfig(
            str(logging_conf_path), disable_existing_loggers=False
        )  # NOSONAR
    else:
        # Fallback to basic logging if config file not found, still as JSON
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logging.basicConfig(level=logging.INFO, handlers=[handler])  # NOSONAR

    # Adjust third-party library logging levels
    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    logging.getLogger("fastapi").setLevel(logging.WARNING)


def get_application_version(package_name="ina-ground-control"):
    """
    Retrieves the application version for the given package name.

    Args:
        package_name (str): The name of the package to retrieve the version for.
                            Defaults to 'ina-ground-control'.

    Returns:
        str: The version of the application if found.

    Logs:
        INFO: When the version is successfully retrieved.
        WARNING: When the package version cannot be found.
        ERROR: For unexpected exceptions.

    Raises:
        RuntimeError: If an unexpected error occurs while retrieving the version.
    """
    try:
        # Attempt to retrieve the version of the specified package
        version = importlib.metadata.version(package_name)
        logger.info(
            "Successfully retrieved version '%s' for package '%s'.",
            version,
            package_name,
        )
        return version
    except importlib.PackageNotFoundError:
        # Handle the case where the package is not found
        logger.warning("Package '%s' not found. Ensure it is installed.", package_name)
        return "0.0.1"  # Return a default version instead of None
    except Exception as ex:
        # Catch unexpected exceptions and raise a RuntimeError
        logger.error(
            "An unexpected error occurred while retrieving the package version: %s",
            ex,
            exc_info=True,
        )
        raise RuntimeError(
            f"Failed to retrieve version for package '{package_name}'."
        ) from ex


# Mount the static directory
# Mount static directories only if they exist
def mount_static_directory(
    application: FastAPI, path: str, directory: str, name: str
) -> None:
    """Mount a static directory only if it exists."""
    if os.path.exists(directory) and os.path.isdir(directory):
        application.mount(path, StaticFiles(directory=directory), name=name)
        logger.info("Mounted static directory: %s at %s", directory, path)
    else:
        logger.warning(
            "Static directory '%s' does not exist. Skipping mount for %s",
            directory,
            path,
        )
