# tests/unit/test_prometheus_middleware.py
# pylint: disable=redefined-outer-name
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import REGISTRY
from prometheus_client.openmetrics.exposition import generate_latest

from ina_ground_control.routers import management
from ina_ground_control.utils.prometheus import PrometheusMiddleware, normalize_project

PROJECT = "test-gc"


def _sample(name: str, labels: dict) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def _build_app() -> FastAPI:
    app = FastAPI()

    @app.get("/items/{item_id}")
    def get_item(item_id: int):
        return {"id": item_id}

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom")

    app.include_router(management.router)
    app.add_middleware(PrometheusMiddleware, project="Test GC")
    return app


@pytest.fixture
def client():
    return TestClient(_build_app(), raise_server_exceptions=False)


def test_normalize_project():
    assert normalize_project("Ground Control API") == "ground-control-api"
    assert normalize_project("ground-control") == "ground-control"


def test_app_info_uses_project_label(client):
    # The middleware stack is built on the first request
    client.get("/items/1")
    assert _sample("fastapi_app_info", {"project": PROJECT}) == 1.0


def test_request_metrics_use_route_template(client):
    labels = {"method": "GET", "path": "/items/{item_id}", "project": PROJECT}
    before_requests = _sample("fastapi_http_requests_total", labels)
    before_responses = _sample(
        "fastapi_http_responses_total", {**labels, "status_code": "200"}
    )
    before_count = _sample("fastapi_http_request_duration_seconds_count", labels)

    assert client.get("/items/1").status_code == 200
    assert client.get("/items/2").status_code == 200

    assert _sample("fastapi_http_requests_total", labels) == before_requests + 2
    assert (
        _sample("fastapi_http_responses_total", {**labels, "status_code": "200"})
        == before_responses + 2
    )
    assert (
        _sample("fastapi_http_request_duration_seconds_count", labels)
        == before_count + 2
    )
    # Raw URLs never become a label value
    assert (
        _sample(
            "fastapi_http_requests_total",
            {"method": "GET", "path": "/items/1", "project": PROJECT},
        )
        == 0.0
    )
    assert _sample("fastapi_http_requests_in_progress", labels) == 0.0


def test_exceptions_are_counted_and_in_progress_reset(client):
    labels = {"method": "GET", "path": "/boom", "project": PROJECT}
    before_exceptions = _sample(
        "fastapi_http_exceptions_total", {**labels, "exception_type": "RuntimeError"}
    )
    before_500 = _sample(
        "fastapi_http_responses_total", {**labels, "status_code": "500"}
    )

    assert client.get("/boom").status_code == 500

    assert (
        _sample(
            "fastapi_http_exceptions_total",
            {**labels, "exception_type": "RuntimeError"},
        )
        == before_exceptions + 1
    )
    assert (
        _sample("fastapi_http_responses_total", {**labels, "status_code": "500"})
        == before_500 + 1
    )
    assert _sample("fastapi_http_requests_in_progress", labels) == 0.0


def test_management_endpoints_are_excluded(client):
    client.get("/management/health")
    client.get("/management/metrics")

    for path in ("/management/health", "/management/metrics"):
        assert (
            _sample(
                "fastapi_http_requests_total",
                {"method": "GET", "path": path, "project": PROJECT},
            )
            == 0.0
        )


def test_metrics_content_negotiation(client):
    text = client.get("/management/metrics")
    assert text.status_code == 200
    assert text.headers["content-type"].startswith("text/plain")
    assert "fastapi_http_requests_total" in text.text

    openmetrics = client.get(
        "/management/metrics",
        headers={"Accept": "application/openmetrics-text; version=1.0.0"},
    )
    assert openmetrics.status_code == 200
    assert openmetrics.headers["content-type"].startswith(
        "application/openmetrics-text"
    )
    assert openmetrics.text.rstrip().endswith("# EOF")


def test_no_exemplar_without_valid_span(client):
    """Without tracing, no exemplar with an all-zero TraceID is attached."""
    client.get("/items/3")
    assert (
        'TraceID="00000000000000000000000000000000"'
        not in generate_latest(REGISTRY).decode()
    )


def test_exemplar_links_to_active_trace(span_exporter, tracer_provider):
    """The FastAPI server span is active in the middleware: its trace id is the exemplar."""
    app = _build_app()
    FastAPIInstrumentor.instrument_app(
        app, tracer_provider=tracer_provider, excluded_urls="/management/.*"
    )
    try:
        with TestClient(app) as client:
            assert client.get("/items/42").status_code == 200
    finally:
        FastAPIInstrumentor.uninstrument_app(app)

    server_spans = [s for s in span_exporter.get_finished_spans() if s.parent is None]
    assert server_spans, "the request should produce a server span"
    trace_id = f"{server_spans[0].context.trace_id:032x}"
    assert f'TraceID="{trace_id}"' in generate_latest(REGISTRY).decode()
