"""
telemetry_service.py
This module provides a telemetry service to instrument FastAPI with OpenTelemetry
(Prometheus metrics, OTLP traces, trace-correlated logs) and the error events
logged for Loki.

Same structure as the Toolbox ``ina_toolbox_ia/service/telemetry_service.py``:
the service is a singleton (``TelemetryService.instance``) holding the meter
and the tracer; the ``emit_error_event`` static method logs the error events
on the ``ina_ground_control.events`` logger.
"""

import json
import logging
import os
import sys
from typing import Any

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.metrics import get_meter_provider, set_meter_provider
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.semconv.resource import ResourceAttributes

from ina_ground_control import logger, settings
from ina_ground_control.utils.application_helpers import JsonFormatter

_EVENTS_LOGGER_NAME = "ina_ground_control.events"
# Request lines logged by ``main.log_user`` (active users panel)
_REQUESTS_LOGGER_NAME = "ina_ground_control.requests"
_METER_NAME = "GroundControl"
# Requests to these paths produce neither spans nor HTTP metrics (probes, scrapes)
_EXCLUDED_URLS = "/management/.*"
# Error messages are truncated in the events to keep the Loki panels readable
_ERROR_MESSAGE_MAX_LENGTH = 300


def current_trace_ids() -> tuple[str | None, str | None]:
    """Return ``(trace_id, span_id)`` of the active span, or ``(None, None)``.

    Hex-encoded with the canonical OTLP widths (32/16 chars) so the values
    line up with Tempo lookups and Grafana's derivedFields regex.
    """
    ctx = trace.get_current_span().get_span_context()
    if not ctx or not ctx.is_valid:
        return None, None
    return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"


def _emit_event(event_name: str, payload: dict[str, Any]) -> None:
    """JSON-encode and log a single event line on the events logger.

    Defensive: telemetry must never break a request. Any failure is logged
    at ``DEBUG`` and swallowed.
    """
    try:
        logging.getLogger(_EVENTS_LOGGER_NAME).info(
            json.dumps(payload, ensure_ascii=False, default=str),
            extra={"tags": {"event": event_name}},
        )
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Failed to emit %s event", event_name, exc_info=True)


def _otlp_traces_endpoint() -> str:
    """OTLP/HTTP traces endpoint from the standard OpenTelemetry variables."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    if endpoint:
        return endpoint
    base = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
    return base.rstrip("/") + "/v1/traces"


class TelemetryService:  # pylint: disable=too-many-instance-attributes
    """
    Service for handling OpenTelemetry instrumentation in FastAPI.

    The TracerProvider is created before FastAPI is instrumented, so the server
    span is active in the middlewares (PrometheusMiddleware exemplars, logs).
    """

    instance: "TelemetryService | None" = None

    def __init__(self, application: FastAPI, sql_alchemy_engine):
        self.application = application
        # Fetch Kubernetes metadata from environment variables
        self.resource = Resource.create(
            {
                ResourceAttributes.SERVICE_NAME: settings.otel_service_name,
                ResourceAttributes.SERVICE_NAMESPACE: settings.otel_project,
                ResourceAttributes.SERVICE_VERSION: settings.version,
                ResourceAttributes.DEPLOYMENT_ENVIRONMENT: settings.environment,
                ResourceAttributes.K8S_NAMESPACE_NAME: os.getenv(
                    "KUBERNETES_NAMESPACE", "unknown-namespace"
                ),
                ResourceAttributes.K8S_POD_NAME: os.getenv(
                    "KUBERNETES_POD_NAME", "unknown-pod"
                ),
                ResourceAttributes.K8S_POD_UID: os.getenv(
                    "KUBERNETES_POD_UID", "unknown-pod-uid"
                ),
                ResourceAttributes.K8S_NODE_NAME: os.getenv(
                    "KUBE_NODE_NAME", "unknown-node"
                ),
            }
        )
        self.tracer_provider: TracerProvider | None = None
        self._setup_metrics()
        self._setup_tracing()
        self._setup_event_logging()
        # Adds otelTraceID / otelSpanID to every log record (JsonFormatter)
        LoggingInstrumentor().instrument(set_logging_format=False)
        if sql_alchemy_engine is not None:
            SQLAlchemyInstrumentor().instrument(engine=sql_alchemy_engine)
        else:
            logger.warning("SQLAlchemyInstrumentor is not initialized")
        FastAPIInstrumentor.instrument_app(
            self.application, excluded_urls=_EXCLUDED_URLS
        )

        TelemetryService.instance = self

    def _setup_metrics(self):
        """Setup OpenTelemetry Metrics, exposed through /management/metrics."""
        prometheus_reader = PrometheusMetricReader()
        meter_provider = MeterProvider(
            metric_readers=[prometheus_reader], resource=self.resource
        )
        # Store the Prometheus reader reference (useful if integration is needed elsewhere)
        self.prometheus_reader = prometheus_reader
        set_meter_provider(meter_provider)
        self.meter = get_meter_provider().get_meter(_METER_NAME)

    def _setup_tracing(self) -> None:
        """Setup OpenTelemetry tracing with an OTLP/HTTP exporter (Tempo).

        Enabled by ``GC_OTEL_TRACES_ENABLED=true``; ``OTEL_TRACES_DISABLED=true``
        forces it off (tests, CI). The endpoint is read from
        ``OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`` (preferred) or
        ``OTEL_EXPORTER_OTLP_ENDPOINT``, ``http://localhost:4318`` by default.
        Without a TracerProvider every span is a no-op.
        """
        self.tracer = trace.get_tracer(_METER_NAME)
        disabled = os.getenv("OTEL_TRACES_DISABLED", "").lower() in (
            "true",
            "1",
            "yes",
        )
        if not settings.otel_traces_enabled or disabled:
            logger.info("OpenTelemetry tracing disabled")
            return

        endpoint = _otlp_traces_endpoint()
        tracer_provider = TracerProvider(
            resource=self.resource,
            sampler=ParentBased(TraceIdRatioBased(settings.otel_traces_sampler_ratio)),
        )
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint))
        )
        trace.set_tracer_provider(tracer_provider)
        self.tracer_provider = tracer_provider
        # Flush the spans still queued in the BatchSpanProcessor on shutdown
        self.application.router.add_event_handler("shutdown", self.shutdown)
        self.tracer = trace.get_tracer(_METER_NAME)
        # Keycloak, SPARQL and plugin calls appear in the service map
        # (the local Loki push of the logs, also made with requests, is left out)
        RequestsInstrumentor().instrument(excluded_urls=settings.loki_url or None)
        HTTPXClientInstrumentor().instrument()
        logger.info(
            "OpenTelemetry tracing initialised — exporter=%s, sampler_ratio=%s",
            endpoint,
            settings.otel_traces_sampler_ratio,
        )

    def _setup_event_logging(self) -> None:
        """Wire the ``ina_ground_control.events`` logger for the observability pipelines.

        Events go to stdout as one JSON object per line, through a dedicated
        handler with a ``%(message)s`` formatter and ``propagate = False``:
        their fields stay at the top level of the line (``| json`` in LogQL)
        instead of being nested in the ``message`` of the JsonFormatter.

        stdout is collected by Fluent Bit in deployed environments, hence the
        "Cluster" option of the ``log_selector`` panel variable.

        As in the Toolbox, a direct Loki push handler is added on top only when
        ``GC_LOKI_URL`` is set — the local docker-compose stack, which has no
        log collector ("Local" option of ``log_selector``). It covers the events
        and the request lines of ``main.log_user`` (active users panel). It is
        deliberately not defaulted to localhost: in a cluster that endpoint is
        dead, and every log line would then cost a failed connection plus a
        traceback from the logging machinery. ``GC_LOKI_DISABLED=true`` skips
        it even when the URL is set.
        """
        events_logger = logging.getLogger(_EVENTS_LOGGER_NAME)
        events_logger.setLevel(logging.INFO)
        events_logger.propagate = False
        if not any(
            getattr(h, "_gc_events_stdout", False) for h in events_logger.handlers
        ):
            stdout_handler = logging.StreamHandler(sys.stdout)
            stdout_handler.setFormatter(logging.Formatter("%(message)s"))
            # pylint: disable-next=protected-access
            stdout_handler._gc_events_stdout = True  # type: ignore[attr-defined]
            events_logger.addHandler(stdout_handler)

        url = settings.loki_url
        if not url or settings.loki_disabled:
            return

        try:
            # Local stack only: imported here so a deployed image never needs it
            import logging_loki  # pylint: disable=import-outside-toplevel

            events_handler = logging_loki.LokiHandler(
                url=url,
                tags={"service_name": settings.otel_service_name},
                version="1",
            )
            requests_handler = logging_loki.LokiHandler(
                url=url,
                tags={"service_name": settings.otel_service_name},
                version="1",
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning("Loki logging handler could not be initialised — %s", exc)
            return

        # Events are already JSON; request lines go through the JsonFormatter
        events_handler.setFormatter(logging.Formatter("%(message)s"))
        events_logger.addHandler(events_handler)
        requests_handler.setFormatter(JsonFormatter())
        logging.getLogger(_REQUESTS_LOGGER_NAME).addHandler(requests_handler)
        logger.info("Loki log push initialised — endpoint=%s", url)

    def shutdown(self) -> None:
        """Export the pending spans and stop the tracer provider, if tracing is on."""
        if self.tracer_provider is not None:
            self.tracer_provider.shutdown()

    @staticmethod
    def emit_error_event(
        *,
        kind: str,
        user_email: str | None,
        error_class: str,
        error_message: str | None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Emit a structured ``error`` event for the Loki error breakdown panel.

        ``kind`` mirrors the originating pipeline (``api``…) so the dashboard
        can filter by failure source. ``error_message`` is truncated to 300
        chars to keep panel rows scannable.
        """
        trace_id, span_id = current_trace_ids()
        payload: dict[str, Any] = {
            "event": "error",
            "kind": kind,
            "user_email": user_email,
            "error_class": error_class,
            "error_message": (error_message or "")[:_ERROR_MESSAGE_MAX_LENGTH],
            "trace_id": trace_id,
            "span_id": span_id,
        }
        if extra:
            payload.update(extra)
        _emit_event("error", payload)
