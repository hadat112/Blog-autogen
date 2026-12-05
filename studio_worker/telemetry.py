"""Allowlisted local diagnostics shared by all Studio components."""
import json
import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace.export import BatchSpanProcessor

ALLOWED = {"run_id", "step", "attempt_id", "status", "duration_ms", "model", "error_code"}


def configure():
    provider = TracerProvider(resource=Resource.create({"service.name": "story-studio", "openinference.project.name": "story-studio"}))
    endpoint = os.getenv("STUDIO_OTLP_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(
            endpoint=endpoint, timeout=2,
        )))
    trace.set_tracer_provider(provider)
    log = logging.getLogger("story_autogen.studio")
    if not log.handlers:
        Path("var/logs").mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler("var/logs/studio.jsonl", maxBytes=5_000_000, backupCount=3)
        handler.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False


def event(name, **fields):
    context = trace.get_current_span().get_span_context()
    logging.getLogger("story_autogen.studio").info(json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": name, "trace_id": f"{context.trace_id:032x}",
        "span_id": f"{context.span_id:016x}",
        **{key: value for key, value in fields.items() if key in ALLOWED},
    }))
