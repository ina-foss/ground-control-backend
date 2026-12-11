"""
This module provides a custom exception handler for FastAPI applications, enabling
structured error responses and unified logging for various exception types.

"""

import logging
from http import HTTPStatus

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from ina_ground_control.exception.exceptions import (
    GroundControlException,
    GroundControlRequestValidationError,
    UnexpectedError,
)
from ina_ground_control.services.telemetry_service import (
    TelemetryService,
    current_trace_ids,
)


async def default_exception_handler(request: Request, exception: Exception):
    """
    Handles custom exception behavior for FastAPI applications by processing the exception
    into a structured response. It also logs the exception details with additional context
    information including the HTTP status code, error code, UUID, and user login.

    The function specifically maps FastAPI validation errors and general exceptions to
    application-specific exceptions (`GroundControlRequestValidationError` and
    `UnexpectedError`) to unify error handling and logging. If an error occurs during
    exception processing, it defaults to returning a general `UnexpectedError`.

    :param request: The HTTP request object from FastAPI, containing request-specific data.
    :type request: Request
    :param exception: The exception instance to be processed into an error response.
    :type exception: Exception
    :return: A JSON response containing the HTTP status, formatted error details, error
        code, UUID, raw error message and the trace / span IDs of the request (``null``
        when tracing is disabled), to look the request up in Tempo.
    :rtype: JSONResponse
    """
    extra = {}
    try:
        if isinstance(exception, RequestValidationError):
            exception = GroundControlRequestValidationError()
        elif not isinstance(exception, GroundControlException):
            exception = UnexpectedError()
    except Exception as e:
        logging.getLogger("errors").error("Error handling exception: %s", str(e))
        exception = UnexpectedError()

    short_message = exception.formatted_str()
    trace_id, span_id = current_trace_ids()
    http_status = int(
        getattr(exception, "http_status", HTTPStatus.INTERNAL_SERVER_ERROR)
    )
    extra.update(
        {
            "code": getattr(exception, "code", "UNKNOWN_ERROR"),
            "uuid": getattr(exception, "uuid", None),
            "http_status": http_status,
            "login": request.headers.get("oidc-login", None),
        }
    )

    logging.getLogger("errors").error(short_message, extra=extra, exc_info=True)
    # Client errors (404, validation…) are not failures of the service: only
    # server errors feed the error breakdown panel and its alerts.
    if http_status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        user = request.scope.get("user")
        TelemetryService.emit_error_event(
            kind="api",
            error_class=str(extra["code"]),
            error_message=short_message,
            user_email=(
                user.get("email")
                if isinstance(user, dict)
                else getattr(user, "email", None)
            ),
            extra={
                "uuid": extra["uuid"],
                "http_status": http_status,
                "http_method": request.scope.get("method"),
                "http_path": request.scope.get("path"),
            },
        )

    return JSONResponse(
        status_code=exception.http_status,
        content={
            "code": exception.code,
            "uuid": exception.uuid,
            "message": exception.formatted_str(),
            "raw_message": exception.message,
            "trace_id": trace_id,
            "span_id": span_id,
        },
    )
