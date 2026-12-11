# tests/unit/test_json_formatter.py
import json
import logging
import sys

from ina_ground_control.utils.application_helpers import JsonFormatter


def _record(message, *args, exc_info=None, **extra):
    record = logging.LogRecord(
        "ina_ground_control.test", logging.INFO, __file__, 1, message, args, exc_info
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_message_with_quotes_and_new_lines_is_valid_json():
    line = JsonFormatter().format(_record('say "hello"\nthen %s', "bye"))

    payload = json.loads(line)
    assert "\n" not in line
    assert payload["message"] == 'say "hello"\nthen bye'
    assert payload["level"] == "INFO"
    assert payload["logger"] == "ina_ground_control.test"
    assert payload["timestamp"].endswith("Z")
    assert "trace_id" not in payload


def test_trace_ids_are_added_inside_a_span(tracer_provider):
    tracer = tracer_provider.get_tracer("test")
    with tracer.start_as_current_span("work") as span:
        payload = json.loads(JsonFormatter().format(_record("in span")))
        context = span.get_span_context()

    assert payload["trace_id"] == f"{context.trace_id:032x}"
    assert payload["span_id"] == f"{context.span_id:016x}"


def test_trace_ids_from_logging_instrumentation():
    payload = json.loads(
        JsonFormatter().format(
            _record("x", otelTraceID="a" * 32, otelSpanID="b" * 16, otelServiceName="s")
        )
    )
    assert payload["trace_id"] == "a" * 32
    assert payload["span_id"] == "b" * 16
    assert "otelServiceName" not in payload


def test_extra_fields_and_exception():
    try:
        raise ValueError("bad")
    except ValueError:
        record = _record("failed", exc_info=sys.exc_info(), user_email="jdoe@ina.fr")

    payload = json.loads(JsonFormatter().format(record))
    assert payload["user_email"] == "jdoe@ina.fr"
    assert "ValueError: bad" in payload["exc_info"]
