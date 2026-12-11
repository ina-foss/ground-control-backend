# tests/unit/test_telemetry_service.py
import json
import logging
import sys
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.semconv.resource import ResourceAttributes

from ina_ground_control import settings
from ina_ground_control.services import telemetry_service
from ina_ground_control.services.telemetry_service import (
    TelemetryService,
    _otlp_traces_endpoint,
)

MODULE = "ina_ground_control.services.telemetry_service"


@pytest.fixture
def fastapi_app():
    return FastAPI()


@pytest.fixture
def instrumentors():
    """Patch the instrumentors: they patch libraries globally."""
    with (
        patch(f"{MODULE}.SQLAlchemyInstrumentor") as sql,
        patch(f"{MODULE}.FastAPIInstrumentor") as fastapi,
        patch(f"{MODULE}.RequestsInstrumentor") as requests_,
        patch(f"{MODULE}.HTTPXClientInstrumentor") as httpx_,
    ):
        yield Mock(sql=sql, fastapi=fastapi, requests=requests_, httpx=httpx_)


@pytest.fixture
def service(fastapi_app, instrumentors):
    return TelemetryService(application=fastapi_app, sql_alchemy_engine=None)


@pytest.fixture
def events(caplog):
    """Business events logged on the events logger (propagation re-enabled)."""
    events_logger = logging.getLogger(telemetry_service._EVENTS_LOGGER_NAME)
    previous = events_logger.propagate
    events_logger.propagate = True
    caplog.set_level(logging.INFO, logger=telemetry_service._EVENTS_LOGGER_NAME)

    def read():
        return [
            json.loads(record.getMessage())
            for record in caplog.records
            if record.name == telemetry_service._EVENTS_LOGGER_NAME
        ]

    yield read
    events_logger.propagate = previous


def test_telemetry_service_initialization(fastapi_app, instrumentors):
    """TelemetryService can be instantiated without a SQLAlchemy engine."""
    service = TelemetryService(application=fastapi_app, sql_alchemy_engine=None)

    assert service.application == fastapi_app
    assert service.prometheus_reader is not None
    assert service.meter is not None
    assert service.tracer is not None
    assert TelemetryService.instance is service
    instrumentors.sql().instrument.assert_not_called()
    instrumentors.fastapi.instrument_app.assert_called_once_with(
        fastapi_app, excluded_urls="/management/.*"
    )


def test_telemetry_service_with_sqlalchemy(fastapi_app, instrumentors):
    """SQLAlchemyInstrumentor is called when an engine is provided."""
    fake_engine = Mock()
    TelemetryService(application=fastapi_app, sql_alchemy_engine=fake_engine)

    instrumentors.sql().instrument.assert_called_once_with(engine=fake_engine)
    instrumentors.fastapi.instrument_app.assert_called_once()


def test_resource_uses_service_settings(service):
    """The resource carries the GC service name, not the Toolbox one."""
    attributes = service.resource.attributes

    assert attributes[ResourceAttributes.SERVICE_NAME] == settings.otel_service_name
    assert attributes[ResourceAttributes.SERVICE_NAME] == "ground-control-backend"
    assert attributes[ResourceAttributes.SERVICE_NAMESPACE] == settings.otel_project
    assert ResourceAttributes.DEPLOYMENT_ENVIRONMENT in attributes


def test_tracing_disabled_by_default(fastapi_app, instrumentors):
    """No TracerProvider (hence no OTLP export) unless tracing is enabled."""
    with (
        patch.object(settings, "otel_traces_enabled", False),
        patch(f"{MODULE}.trace.set_tracer_provider") as set_provider,
    ):
        service = TelemetryService(application=fastapi_app, sql_alchemy_engine=None)

    assert service.tracer_provider is None
    set_provider.assert_not_called()
    instrumentors.requests().instrument.assert_not_called()


def test_tracing_forced_off_in_tests(fastapi_app, instrumentors, monkeypatch):
    """OTEL_TRACES_DISABLED wins over the setting (tests, CI)."""
    monkeypatch.setenv("OTEL_TRACES_DISABLED", "true")
    with (
        patch.object(settings, "otel_traces_enabled", True),
        patch(f"{MODULE}.trace.set_tracer_provider") as set_provider,
    ):
        service = TelemetryService(application=fastapi_app, sql_alchemy_engine=None)

    assert service.tracer_provider is None
    set_provider.assert_not_called()


def test_tracing_enabled(fastapi_app, instrumentors, monkeypatch):
    """When enabled, a TracerProvider exporting OTLP is set before FastAPI is instrumented."""
    monkeypatch.setenv("OTEL_TRACES_DISABLED", "false")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://tempo:4318")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    calls = []
    with (
        patch.object(settings, "otel_traces_enabled", True),
        patch(
            f"{MODULE}.trace.set_tracer_provider",
            side_effect=lambda provider: calls.append("set_tracer_provider"),
        ),
        patch(f"{MODULE}.OTLPSpanExporter") as exporter,
    ):
        instrumentors.fastapi.instrument_app.side_effect = (
            lambda *a, **kw: calls.append("instrument_app")
        )
        service = TelemetryService(application=fastapi_app, sql_alchemy_engine=None)

    assert isinstance(service.tracer_provider, TracerProvider)
    exporter.assert_called_once_with(endpoint="http://tempo:4318/v1/traces")
    assert calls == ["set_tracer_provider", "instrument_app"]
    instrumentors.requests().instrument.assert_called_once()
    instrumentors.httpx().instrument.assert_called_once()
    assert service.shutdown in fastapi_app.router.on_shutdown
    with patch.object(service.tracer_provider, "shutdown") as provider_shutdown:
        service.shutdown()
    provider_shutdown.assert_called_once_with()
    service.tracer_provider.shutdown()


def test_shutdown_without_tracing(service, fastapi_app):
    """Tracing off: no provider to flush, no shutdown hook registered."""
    assert service.tracer_provider is None
    assert service.shutdown not in fastapi_app.router.on_shutdown
    service.shutdown()


def test_otlp_traces_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert _otlp_traces_endpoint() == "http://localhost:4318/v1/traces"

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318/")
    assert _otlp_traces_endpoint() == "http://collector:4318/v1/traces"

    monkeypatch.setenv(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://tempo:4318/v1/traces"
    )
    assert _otlp_traces_endpoint() == "http://tempo:4318/v1/traces"


def test_event_logging_setup_is_idempotent(fastapi_app, instrumentors):
    """Events go to stdout through one dedicated handler, not to the root logger."""
    TelemetryService(application=fastapi_app, sql_alchemy_engine=None)
    TelemetryService(application=fastapi_app, sql_alchemy_engine=None)
    events_logger = logging.getLogger(telemetry_service._EVENTS_LOGGER_NAME)

    assert events_logger.propagate is False
    handlers = [
        h for h in events_logger.handlers if getattr(h, "_gc_events_stdout", False)
    ]
    assert len(handlers) == 1
    assert handlers[0].formatter._fmt == "%(message)s"


def test_event_carries_trace_ids(events, tracer_provider):
    tracer = tracer_provider.get_tracer("test")
    with tracer.start_as_current_span("request") as span:
        TelemetryService.emit_error_event(
            kind="api", user_email="a@b.fr", error_class="E", error_message=None
        )
        context = span.get_span_context()

    (event,) = events()
    assert event["trace_id"] == f"{context.trace_id:032x}"
    assert event["span_id"] == f"{context.span_id:016x}"


def test_error_event_truncates_message(events):
    TelemetryService.emit_error_event(
        kind="api",
        user_email="jdoe@ina.fr",
        error_class="RESOURCE_NOT_FOUND",
        error_message="x" * 500,
        extra={"http_status": 404},
    )

    (event,) = events()
    assert event["event"] == "error"
    assert event["user_email"] == "jdoe@ina.fr"
    assert len(event["error_message"]) == telemetry_service._ERROR_MESSAGE_MAX_LENGTH
    assert event["http_status"] == 404


def test_emit_event_never_raises(events):
    with patch(f"{MODULE}.json.dumps", side_effect=TypeError("boom")):
        telemetry_service._emit_event("error", {"kind": "api"})

    assert events() == []


def test_loki_push_skipped_without_logging_loki(fastapi_app, instrumentors, caplog):
    """A missing python-logging-loki only disables the local Loki push."""
    requests_logger = logging.getLogger(telemetry_service._REQUESTS_LOGGER_NAME)
    handlers_before = list(requests_logger.handlers)
    with (
        patch.object(settings, "loki_url", "http://loki:3100/loki/api/v1/push"),
        patch.object(settings, "loki_disabled", False),
        patch.dict(sys.modules, {"logging_loki": None}),
        caplog.at_level(logging.WARNING),
    ):
        TelemetryService(application=fastapi_app, sql_alchemy_engine=None)

    assert requests_logger.handlers == handlers_before
    assert "Loki logging handler could not be initialised" in caplog.text
