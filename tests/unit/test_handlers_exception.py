import json
from unittest.mock import patch

import pytest
from fastapi import Request
from fastapi.exceptions import RequestValidationError

from ina_ground_control.exception.exceptions import (
    GroundControlException,
    GroundControlRequestValidationError,
    UnexpectedError,
)
from ina_ground_control.exception.handlers import default_exception_handler


@pytest.mark.asyncio
async def test_default_exception_handler_with_request_validation_error():
    request = Request(scope={"type": "http", "headers": []})
    exc = RequestValidationError([])
    response = await default_exception_handler(request, exc)

    body = json.loads(response.body.decode())
    assert response.status_code == 422
    assert body["code"] == "VALIDATION_ERROR"
    assert "Invalid request parameters" in body["message"]


@pytest.mark.asyncio
async def test_default_exception_handler_with_unexpected_exception():
    request = Request(scope={"type": "http", "headers": []})
    exc = Exception("Some error")
    response = await default_exception_handler(request, exc)

    body = json.loads(response.body.decode())
    assert response.status_code == 500
    assert body["code"] == "INTERNAL_SERVER_ERROR"
    assert "An unexpected error occurred" in body["message"]


@pytest.mark.asyncio
async def test_default_exception_handler_with_ground_control_exception():
    from ina_ground_control.exception.exceptions import ErrorCode

    request = Request(scope={"type": "http", "headers": []})

    # Create a GroundControlException with a proper ErrorCode
    exc = GroundControlException(error=ErrorCode.INTERNAL_SERVER_ERROR)
    response = await default_exception_handler(request, exc)

    body = json.loads(response.body.decode())
    assert response.status_code == 500
    assert body["code"] == "INTERNAL_SERVER_ERROR"
    assert "An unexpected error occurred" in body["message"]


@pytest.mark.asyncio
async def test_default_exception_handler_error_during_handling(monkeypatch):
    request = Request(scope={"type": "http", "headers": []})

    # Patch GroundControlRequestValidationError to raise an exception during init
    def mock_init(self):
        raise Exception("init error")

    monkeypatch.setattr(
        "ina_ground_control.exception.exceptions.GroundControlRequestValidationError.__init__",
        mock_init,
    )

    exc = RequestValidationError([])
    response = await default_exception_handler(request, exc)

    body = json.loads(response.body.decode())
    assert response.status_code == 500
    assert body["code"] == "INTERNAL_SERVER_ERROR"
    assert "An unexpected error occurred" in body["message"]


@pytest.mark.asyncio
async def test_default_exception_handler_without_span_has_no_trace_id():
    request = Request(scope={"type": "http", "headers": []})
    response = await default_exception_handler(request, Exception("Some error"))

    body = json.loads(response.body.decode())
    assert body["trace_id"] is None
    assert body["span_id"] is None


def test_error_response_carries_request_trace_id(tracer_provider, span_exporter):
    """The handler runs inside the FastAPI server span: its trace / span IDs are returned."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    from ina_ground_control.exception.exceptions import ErrorCode

    app = FastAPI()
    app.add_exception_handler(GroundControlException, default_exception_handler)

    @app.get("/boom")
    def boom():
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Task", id=1
        )

    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)
    try:
        response = TestClient(app).get("/boom")
    finally:
        FastAPIInstrumentor.uninstrument_app(app)

    body = response.json()
    assert response.status_code == 404
    (server_span,) = [s for s in span_exporter.get_finished_spans() if s.parent is None]
    assert body["trace_id"] == f"{server_span.context.trace_id:032x}"
    assert body["span_id"] == f"{server_span.context.span_id:016x}"


@pytest.mark.asyncio
async def test_client_error_emits_no_error_event():
    """4xx are not service failures: no event for the error breakdown panel."""
    request = Request(scope={"type": "http", "headers": []})
    with patch(
        "ina_ground_control.exception.handlers.TelemetryService.emit_error_event"
    ) as emit:
        response = await default_exception_handler(request, RequestValidationError([]))

    assert response.status_code == 422
    emit.assert_not_called()


@pytest.mark.asyncio
async def test_server_error_emits_error_event():
    request = Request(
        scope={"type": "http", "headers": [], "method": "GET", "path": "/boom"}
    )
    with patch(
        "ina_ground_control.exception.handlers.TelemetryService.emit_error_event"
    ) as emit:
        response = await default_exception_handler(request, Exception("Some error"))

    assert response.status_code == 500
    emit.assert_called_once()
    kwargs = emit.call_args.kwargs
    assert kwargs["kind"] == "api"
    assert isinstance(kwargs["error_class"], str)
    assert kwargs["extra"]["http_status"] == 500
    assert kwargs["extra"]["http_path"] == "/boom"
