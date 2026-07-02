from __future__ import annotations

import json
import logging
import os
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator
import keyring

try:
    from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    CONTENT_TYPE_LATEST = "text/plain; version=0.0.4; charset=utf-8"
    Counter = None  # type: ignore[assignment]
    Histogram = None  # type: ignore[assignment]
    generate_latest = None  # type: ignore[assignment]


_IMPORT_CONTEXT: ContextVar[dict[str, Any]] = ContextVar("finance_etl_import_context", default={})
_LOGGING_CONFIGURED = False
_TRACING_CONFIGURED = False


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(inner) for key, inner in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


def _current_trace_fields() -> dict[str, str]:
    try:
        from opentelemetry import trace
    except ModuleNotFoundError:  # pragma: no cover - optional dependency
        return {}

    span = trace.get_current_span()
    if span is None:
        return {}

    context = span.get_span_context()
    if not getattr(context, "is_valid", False):
        return {}

    return {
        "trace_id": f"{context.trace_id:032x}",
        "span_id": f"{context.span_id:016x}",
    }


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(_current_trace_fields())
        payload.update(_json_safe(_IMPORT_CONTEXT.get()))

        for key, value in record.__dict__.items():
            if key.startswith("_") or key in {
                "args",
                "created",
                "exc_info",
                "exc_text",
                "filename",
                "funcName",
                "levelname",
                "levelno",
                "lineno",
                "message",
                "module",
                "msecs",
                "msg",
                "name",
                "pathname",
                "process",
                "processName",
                "relativeCreated",
                "stack_info",
                "thread",
                "threadName",
            }:
                continue
            payload[key] = _json_safe(value)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, sort_keys=True)


def configure_logging() -> None:
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED:
        return

    root = logging.getLogger()
    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    root.setLevel(level)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._finance_etl_handler = True  # type: ignore[attr-defined]

    for existing in list(root.handlers):
        if getattr(existing, "_finance_etl_handler", False):
            root.removeHandler(existing)

    root.addHandler(handler)

    # Route Uvicorn loggers through the root JSON handler so Grafana/Loki can
    # parse access and error logs consistently alongside ETL job events.
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(logger_name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
        uvicorn_logger.setLevel(level)

    _LOGGING_CONFIGURED = True


@contextmanager
def import_context(**fields: Any) -> Iterator[None]:
    current = dict(_IMPORT_CONTEXT.get())
    for key, value in fields.items():
        if value is not None:
            current[key] = value
    token = _IMPORT_CONTEXT.set(current)
    try:
        yield
    finally:
        _IMPORT_CONTEXT.reset(token)


def set_span_attributes(**attributes: Any) -> None:
    try:
        from opentelemetry import trace
    except ModuleNotFoundError:  # pragma: no cover - optional dependency
        return

    span = trace.get_current_span()
    if span is None:
        return

    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, value)


@contextmanager
def start_span(name: str, **attributes: Any) -> Iterator[None]:
    try:
        from opentelemetry import trace
    except ModuleNotFoundError:  # pragma: no cover - optional dependency
        yield
        return

    tracer = trace.get_tracer("finance_etl")
    with tracer.start_as_current_span(name) as span:
        for key, value in attributes.items():
            if value is not None:
                span.set_attribute(key, value)
        yield


def configure_tracing(app: Any | None = None) -> None:
    global _TRACING_CONFIGURED
    if _TRACING_CONFIGURED:
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.requests import RequestsInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ModuleNotFoundError:  # pragma: no cover - optional dependency
        return

    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        resource = Resource.create(
            {
                "service.name": keyring.get_password("etl","OTEL_SERVICE_NAME"),
                "service.namespace": keyring.get_password("etl","OTEL_SERVICE_NAMESPACE"),
            }
        )
        provider = TracerProvider(resource=resource)
        endpoint = (
            keyring.get_password("etl","OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
            or keyring.get_password("etl","OTEL_EXPORTER_OTLP_ENDPOINT")
        )
        if endpoint:
            exporter = OTLPSpanExporter(
                endpoint=endpoint,
                timeout=int(keyring.get_password("etl","OTEL_EXPORTER_OTLP_TIMEOUT")),
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

    RequestsInstrumentor().instrument()
    if app is not None:
        FastAPIInstrumentor.instrument_app(app)
    _TRACING_CONFIGURED = True


if Counter is not None and Histogram is not None:
    IMPORT_JOBS_CREATED = Counter(
        "finance_etl_import_jobs_created_total",
        "Number of import jobs created.",
        ("source_type",),
    )
    IMPORT_JOBS_FINISHED = Counter(
        "finance_etl_import_jobs_finished_total",
        "Number of import jobs that reached a terminal state.",
        ("source_type", "status"),
    )
    IMPORT_JOB_FAILURES = Counter(
        "finance_etl_import_job_failures_total",
        "Number of import jobs that failed, by error code and stage.",
        ("source_type", "error_code", "stage"),
    )
    IMPORT_JOB_DURATION = Histogram(
        "finance_etl_import_job_duration_seconds",
        "Import job duration in seconds.",
        ("source_type", "status"),
        buckets=(0.1, 0.5, 1, 2, 5, 10, 30, 60, 120, 300, 600),
    )
    IMPORT_FILES_PROCESSED = Counter(
        "finance_etl_import_files_processed_total",
        "Number of files processed by import jobs.",
        ("source_type", "outcome"),
    )
else:  # pragma: no cover - optional dependency
    IMPORT_JOBS_CREATED = None
    IMPORT_JOBS_FINISHED = None
    IMPORT_JOB_FAILURES = None
    IMPORT_JOB_DURATION = None
    IMPORT_FILES_PROCESSED = None


def observe_import_created(source_type: str) -> None:
    if IMPORT_JOBS_CREATED is not None:
        IMPORT_JOBS_CREATED.labels(source_type=source_type).inc()


def observe_import_finished(
    *,
    source_type: str,
    status: str,
    duration_seconds: float,
    processed_files: int = 0,
    error_code: str | None = None,
    stage: str | None = None,
) -> None:
    if IMPORT_JOBS_FINISHED is not None:
        IMPORT_JOBS_FINISHED.labels(source_type=source_type, status=status).inc()
    if IMPORT_JOB_DURATION is not None:
        IMPORT_JOB_DURATION.labels(source_type=source_type, status=status).observe(duration_seconds)
    if processed_files and IMPORT_FILES_PROCESSED is not None:
        IMPORT_FILES_PROCESSED.labels(source_type=source_type, outcome=status).inc(processed_files)
    if status == "failed" and IMPORT_JOB_FAILURES is not None:
        IMPORT_JOB_FAILURES.labels(
            source_type=source_type,
            error_code=error_code or "unknown",
            stage=stage or "unknown",
        ).inc()


def render_metrics() -> tuple[bytes, str]:
    if generate_latest is None:  # pragma: no cover - optional dependency
        return (b"# prometheus_client not installed\n", CONTENT_TYPE_LATEST)
    return (generate_latest(), CONTENT_TYPE_LATEST)
