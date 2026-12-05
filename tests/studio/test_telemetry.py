import io
import json
import logging
from types import SimpleNamespace
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from app.db.session import Base
from app.db.models import Account
from studio_worker.providers import StudioProvider
from studio_worker.telemetry import event


def test_log_allowlist_drops_prompt_and_keys():
    log = logging.getLogger("story_autogen.studio")
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    old_level = log.level
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        event("test", run_id="r1", prompt="secret-canary", api_key="secret-key")
        entry = json.loads(output.getvalue())
        assert entry["run_id"] == "r1"
        assert "timestamp" in entry and "span_id" in entry
        assert "secret" not in output.getvalue()
    finally:
        log.removeHandler(handler)
        log.setLevel(old_level)


def test_failed_trace_export_preserves_model_result_and_masks_content(tmp_path, monkeypatch):
    class OfflineExporter(SpanExporter):
        spans = []
        def export(self, spans):
            self.spans.extend(spans)
            return SpanExportResult.FAILURE
    exporter = OfflineExporter()
    tracing = TracerProvider()
    tracing.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr("studio_worker.providers.trace.get_tracer", tracing.get_tracer)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda *a, **k: SimpleNamespace(
            content='{"ok":true}', model="fake", usage={"prompt_tokens": 2}, finish_reason="stop"))
        result = StudioProvider(db, "ai", "run", client=client).generate(
            "draft", [{"role": "user", "content": "secret-canary"}])
        assert result == {"ok": True}
        assert len(exporter.spans) == 1
        assert "secret-canary" not in str(exporter.spans[0].attributes)
        assert exporter.spans[0].name == "model.call"
    tracing.shutdown()


def test_invalid_model_output_marks_trace_error_without_recording_content(tmp_path, monkeypatch):
    import pytest
    from opentelemetry.trace import StatusCode
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    tracing = TracerProvider()
    tracing.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr("studio_worker.providers.trace.get_tracer", tracing.get_tracer)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Account(id="ai", name="test", type="ai", config={}))
        db.commit()
        client = SimpleNamespace(chat_with_meta=lambda *a, **k: SimpleNamespace(
            content="secret-canary", model="fake", usage={}, finish_reason="stop"))
        with pytest.raises(ValueError):
            StudioProvider(db, "ai", "run", client=client).generate("draft", [{}])
        span = exporter.get_finished_spans()[0]
        assert span.status.status_code == StatusCode.ERROR
        assert not span.events
        assert "secret-canary" not in str(span.attributes)
    tracing.shutdown()
