"""Global configuration for all test files"""

# pylint: disable=redefined-outer-name
import os

# Never export spans during the tests (no collector on localhost:4318), even
# when GC_OTEL_TRACES_ENABLED is set in the local .env.
# Must be set before TelemetryService is instantiated.
os.environ.setdefault("OTEL_TRACES_DISABLED", "true")

import pytest  # noqa: E402
from opentelemetry import trace  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: E402
    InMemorySpanExporter,
)
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from ina_ground_control.models import Base  # noqa: E402

_SPAN_EXPORTER = InMemorySpanExporter()
_TRACER_PROVIDER = TracerProvider()
_TRACER_PROVIDER.add_span_processor(SimpleSpanProcessor(_SPAN_EXPORTER))


@pytest.fixture(scope="session")
def tracer_provider():
    """
    In-memory TracerProvider set as the global one (OpenTelemetry only allows
    setting it once per process), shared by the tests that check spans.
    """
    trace.set_tracer_provider(_TRACER_PROVIDER)
    return _TRACER_PROVIDER


@pytest.fixture
def span_exporter(tracer_provider):  # pylint: disable=unused-argument
    """Spans finished during the test, emptied before and after it."""
    _SPAN_EXPORTER.clear()
    yield _SPAN_EXPORTER
    _SPAN_EXPORTER.clear()


@pytest.fixture(scope="session")
def db_engine():
    """
    Mock the databalse using sqlite
    """
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture(scope="session")
def db_session(db_engine):
    """
    Create the connection session to interract with sqlite
    """
    connection = db_engine.connect()
    transaction = connection.begin()
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = session_factory()
    yield session
    session.close()
    transaction.rollback()
    connection.close()
