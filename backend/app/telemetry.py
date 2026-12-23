import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from time import perf_counter

from opentelemetry import metrics, trace
from sqlalchemy.orm import Session

from app.errors import DomainError

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
cold_start_var: ContextVar[bool | None] = ContextVar("cold_start", default=None)
db_duration_ms_var: ContextVar[float] = ContextVar("db_duration_ms", default=0.0)
serialization_duration_ms_var: ContextVar[float] = ContextVar(
    "serialization_duration_ms", default=0.0
)
mcp_tool_var: ContextVar[str | None] = ContextVar("mcp_tool", default=None)

logger = logging.getLogger("twiggy")
tracer = trace.get_tracer("twiggy")
meter = metrics.get_meter("twiggy")
operations = meter.create_counter("twiggy.operations")
latency = meter.create_histogram("twiggy.operation.duration", unit="ms")
rejections = meter.create_counter("twiggy.policy.rejections")
http_requests = meter.create_counter("twiggy.http.requests")
http_duration = meter.create_histogram("twiggy.http.duration", unit="ms")


def configure(environment: str, endpoint: str | None) -> None:
    if endpoint is None:
        return
    # Lazy-import OTLP exporters and SDK only when an OTLP endpoint is configured.
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
        OTLPMetricExporter,
    )
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
        OTLPSpanExporter,
    )
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {"service.name": "twiggy-commerce", "deployment.environment.name": environment}
    )
    trace_provider = TracerProvider(resource=resource)
    trace_provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces")
        )
    )
    trace.set_tracer_provider(trace_provider)
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=endpoint.rstrip("/") + "/v1/metrics")
    )
    metrics.set_meter_provider(
        MeterProvider(resource=resource, metric_readers=[reader])
    )


def add_db_duration(duration_ms: float) -> None:
    db_duration_ms_var.set(db_duration_ms_var.get() + duration_ms)


def add_serialization_duration(duration_ms: float) -> None:
    serialization_duration_ms_var.set(serialization_duration_ms_var.get() + duration_ms)


@contextmanager
def operation(name: str) -> Iterator[None]:
    start = perf_counter()
    status = "ok"
    with tracer.start_as_current_span(
        name, record_exception=False, set_status_on_exception=False
    ) as span:
        if request_id.get():
            span.set_attribute("twiggy.request_id", request_id.get() or "")
        try:
            yield
        except DomainError as error:
            status = "rejected"
            span.set_attribute("twiggy.error_code", error.problem.code)
            raise
        except Exception:
            status = "error"
            span.set_status(trace.StatusCode.ERROR)
            raise
        finally:
            labels = {"operation": name, "status": status}
            operations.add(1, labels)
            latency.record((perf_counter() - start) * 1000, labels)


def reject(error: DomainError) -> None:
    rejections.add(1, {"code": error.problem.code})


def emit(
    environment: str,
    timestamp: str,
    action: str,
    status: int,
    duration_ms: float,
    trace_id: str | None,
    error_type: str | None,
) -> None:
    labels = {"operation": action, "status": str(status)}
    http_requests.add(1, labels)
    http_duration.record(duration_ms, labels)
    record: dict[str, object] = {
        "timestamp": timestamp,
        "severity": "INFO",
        "service": "twiggy-commerce",
        "environment": environment,
        "request_id": request_id.get(),
        "trace_id": trace_id,
        "operation": action,
        "status": status,
        "duration_ms": round(duration_ms, 2),
        "db_duration_ms": round(db_duration_ms_var.get(), 2),
        "serialization_duration_ms": round(serialization_duration_ms_var.get(), 2),
        "error_type": error_type,
    }
    tool = mcp_tool_var.get()
    if tool is not None:
        record["mcp_tool"] = tool
    cold = cold_start_var.get()
    if cold is not None:
        record["cold_start"] = cold
    logger.info(json.dumps(record, separators=(",", ":")))


def event(
    session: Session,
    user_id: str,
    resource: str,
    kind: str,
    at: datetime,
    payload: dict[str, int | str | bool],
) -> None:
    from app.models import Event

    session.add(
        Event(
            user_id=user_id,
            resource_id=resource,
            kind=kind,
            at=at,
            correlation_id=request_id.get(),
            payload=payload,
        )
    )
