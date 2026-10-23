"""Module Middleware for monitoring FastAPI applications using Prometheus metrics.

Metric names and labels follow the Grafana dashboard 25040
« FastAPI Full Observability » (``fastapi_http_*``, label ``project``).
"""

import time
from typing import Tuple

from opentelemetry import trace
from prometheus_client import Counter, Gauge, Histogram
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Match
from starlette.status import HTTP_500_INTERNAL_SERVER_ERROR
from starlette.types import ASGIApp

INFO = Gauge("fastapi_app_info", "FastAPI application information.", ["project"])
REQUESTS = Counter(
    "fastapi_http_requests_total",
    "Total count of requests by method and path.",
    ["method", "path", "project"],
)
RESPONSES = Counter(
    "fastapi_http_responses_total",
    "Total count of responses by method, path and status codes.",
    ["method", "path", "status_code", "project"],
)
REQUESTS_PROCESSING_TIME = Histogram(
    "fastapi_http_request_duration_seconds",
    "Histogram of requests processing time by path (in seconds)",
    ["method", "path", "project"],
)
EXCEPTIONS = Counter(
    "fastapi_http_exceptions_total",
    "Total count of exceptions raised by path and exception type",
    ["method", "path", "exception_type", "project"],
)
REQUESTS_IN_PROGRESS = Gauge(
    "fastapi_http_requests_in_progress",
    "Gauge of requests by method and path currently being processed",
    ["method", "path", "project"],
)

# Probes and scrapes are not application traffic
EXCLUDED_PATHS = frozenset({"/management/metrics", "/management/health"})


def normalize_project(name: str) -> str:
    """``"Ground Control"`` → ``"ground-control"``: one consistent label value."""
    return "-".join(name.split()).lower()


def current_trace_exemplar() -> dict[str, str] | None:
    """Exemplar of the active span, or None when there is no valid span."""
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None
    return {"TraceID": trace.format_trace_id(span_context.trace_id)}


class PrometheusMiddleware(BaseHTTPMiddleware):
    """
    Middleware for monitoring FastAPI applications using Prometheus metrics.

    This class provides mechanisms to track metrics such as the number of
    requests in progress, API response times, exceptions, and status codes.
    All metrics are labeled with the route template (never the raw URL, to keep
    the cardinality bounded) and the normalized project name.

    :ivar project: Normalized name of the monitored application.
    :type project: str
    """

    def __init__(self, app: ASGIApp, project: str = "fastapi-app") -> None:
        super().__init__(app)
        self.project = normalize_project(project)
        INFO.labels(project=self.project).set(1)

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        method = request.method
        path, is_handled_path = self.get_path(request)

        if not is_handled_path or path in EXCLUDED_PATHS:
            return await call_next(request)

        REQUESTS_IN_PROGRESS.labels(
            method=method, path=path, project=self.project
        ).inc()
        REQUESTS.labels(method=method, path=path, project=self.project).inc()
        before_time = time.perf_counter()
        try:
            response = await call_next(request)
        except BaseException as e:
            status_code = HTTP_500_INTERNAL_SERVER_ERROR
            EXCEPTIONS.labels(
                method=method,
                path=path,
                exception_type=type(e).__name__,
                project=self.project,
            ).inc()
            raise e from None
        else:
            status_code = response.status_code
            after_time = time.perf_counter()
            # The FastAPI server span is active here: link the observation to its trace
            REQUESTS_PROCESSING_TIME.labels(
                method=method, path=path, project=self.project
            ).observe(after_time - before_time, exemplar=current_trace_exemplar())
        finally:
            RESPONSES.labels(
                method=method,
                path=path,
                status_code=status_code,
                project=self.project,
            ).inc()
            REQUESTS_IN_PROGRESS.labels(
                method=method, path=path, project=self.project
            ).dec()

        return response

    @staticmethod
    def get_path(request: Request) -> Tuple[str, bool]:
        for route in request.app.routes:
            match, _ = route.matches(request.scope)
            if match == Match.FULL:
                path = getattr(route, "path", None)
                if path is not None:
                    return path, True

        return request.url.path, False
