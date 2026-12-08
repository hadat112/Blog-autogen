"""Provider calls with persistent attempts and OpenTelemetry spans."""
import json
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import requests
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from app.db.models import Account, StudioAttempt
from app.domain.ai_usage import prompt_cache_usage
from app.services.story_studio_store import PROMPT_VERSION
from app.domain.content_validation import parse_json_object
from app.services.ai_client_factory import create_ai_client
from app.integrations.ai.openai_compatible import AIEmptyResponseError
from app.services.account_service import DEFAULT_AI_BASE_URL
from studio_worker.telemetry import event


def json_messages(messages):
    """Keep structured requests compatible with providers requiring an explicit JSON instruction."""
    result = [dict(message) for message in messages]
    instruction = 'Return exactly one valid JSON object matching the requested schema.'
    if result and result[0].get('role') == 'system':
        content = result[0].get('content') or ''
        if 'json' not in content.casefold():
            result[0]['content'] = content + ' ' + instruction
    else:
        result.insert(0, {'role': 'system', 'content': instruction})
    return result


def save_invalid_response(attempt, content, error):
    """Keep malformed output locally for diagnosis; never send it to logs/traces."""
    try:
        directory = Path('var/studio-response-errors')
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f'{attempt.id}.json'
        path.touch(mode=0o600, exist_ok=True)
        path.write_text(json.dumps({'step': attempt.step, 'model': attempt.model,
            'error': error.msg, 'position': error.pos, 'content': content}, ensure_ascii=False))
    except OSError:
        pass


class StudioProvider:
    def __init__(self, db, account_id, run_id, client=None, profile=None, cancelled=None):
        self.db = db
        self.account = db.get(Account, account_id)
        if self.account is None or self.account.type != "ai":
            raise ValueError("Choose an available AI account")
        if profile:
            from types import SimpleNamespace
            config = {**(self.account.config or {}), 'text_model': profile['model'],
                      'base_url': profile.get('base_url'), 'fallback_text_model': None}
            self.account = SimpleNamespace(id=self.account.id, type='ai', config=config)
        self.client = client or create_ai_client(self.account)
        self.run_id = run_id
        if cancelled is not None:
            self.client.cancelled = cancelled

    def generate(self, step, messages):
        # Retry malformed short structured output once, preserving a separate attempt record.
        limit = 2 if step in {'outline', 'qa_opening', 'repair_opening', 'part_1_boundary'} else 1
        for number in range(limit):
            try:
                return self._generate_once(step, messages)
            except (json.JSONDecodeError, AIEmptyResponseError) as error:
                if number + 1 == limit or getattr(error, 'finish_reason', None) in {'length', 'max_tokens'}:
                    raise

    def _generate_once(self, step, messages):
        messages = json_messages(messages)
        config = self.account.config or {}
        selected_model = config.get("index_model") if step.startswith("index_") else None
        selected_model = selected_model or config.get("text_model") or "configured"
        if selected_model != "configured" and hasattr(self.client, "text_model"):
            self.client.text_model = selected_model
        attempt = StudioAttempt(
            run_id=self.run_id, operation_id=str(uuid.uuid4()),
            step=step, model=selected_model,
        )
        self.db.add(attempt)
        self.db.commit()
        started = time.monotonic()
        with trace.get_tracer(__name__).start_as_current_span("model.call", record_exception=False, set_status_on_exception=False) as span:
            span.set_attribute("studio.run_id", self.run_id)
            span.set_attribute("studio.step", step)
            span.set_attribute("studio.prompt_version", PROMPT_VERSION)
            span.set_attribute("openinference.span.kind", "LLM")
            span.set_attribute("llm.model_name", selected_model)
            result = None
            try:
                budget = {"part_1_boundary": 512, "novelty_ideas": 4096, "novelty_assessment": 2048, "novelty_fingerprint": 2048,
                          "qa_opening": 2048, "repair_opening": 2048,
                          "qa_hook": 1024, "qa_story": 2048, "outline": 2048,
                          "index_analysis": 2048, "summarize_draft": 2048, "index_synthesis": 8192}.get(step, 16000)
                options = {}
                if urlsplit(config.get("base_url") or "").hostname == "api.deepseek.com":
                    # Avoid exhausting the completion budget on hidden reasoning before a story is emitted.
                    options["thinking"] = {"type": "disabled"}
                result = self.client.chat_with_meta(
                    messages, max_output_tokens=budget,
                    response_format={"type": "json_object"},
                    **({"reasoning_effort": "none"} if "gemini" in attempt.model.lower() else {}),
                    **options,
                )
                attempt.usage = result.usage or None
                if result.usage:
                    span.set_attribute("llm.token_count.prompt", result.usage.get("prompt_tokens", 0))
                    span.set_attribute("llm.token_count.completion", result.usage.get("completion_tokens", 0))
                cache = prompt_cache_usage(result.usage)
                if cache["reported"]:
                    span.set_attribute("studio.cached_input_tokens", cache["hit_tokens"])
                    span.set_attribute("studio.uncached_input_tokens", cache["miss_tokens"])
                attempt.model = result.model
                if result.finish_reason in {"length", "max_tokens"}:
                    raise ValueError("AI response was cut off")
                text = result.content.strip()
                disclaimer = "This response is AI-generated, for reference only."
                if text.endswith(disclaimer):
                    text = text[:-len(disclaimer)].rstrip()
                if text.startswith("{"):
                    _, end = json.JSONDecoder().raw_decode(text)
                    if text[end:].strip() == text[:end]:
                        text = text[:end]
                try:
                    parsed = parse_json_object(text)
                except ValueError:
                    if step != "index_synthesis":
                        raise
                    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
                    items = json.loads(fenced.group(1) if fenced else text)
                    if not isinstance(items, list):
                        raise ValueError("Synthesis must return a card object or array")
                    parsed = {"cards": items}
                if step == "index_synthesis" and "cards" not in parsed and "technique" in parsed:
                    parsed = {"cards": [parsed]}
                attempt.status = "completed"
                return parsed
            except Exception as error:
                attempt.status = "cancelled" if isinstance(error, InterruptedError) else "failed"
                code = "provider_or_output_error"
                if isinstance(error, InterruptedError):
                    code = "cancelled"
                elif isinstance(error, AIEmptyResponseError):
                    attempt.usage = error.usage or None
                    code = "output_truncated" if error.finish_reason in {"length", "max_tokens"} else "empty_model_response"
                elif isinstance(error, requests.HTTPError) and error.response is not None:
                    code = f"provider_http_{error.response.status_code}"
                elif isinstance(error, requests.Timeout):
                    code = "provider_timeout"
                elif isinstance(error, json.JSONDecodeError):
                    code = "invalid_json"
                    if result is not None:
                        save_invalid_response(attempt, result.content, error)
                elif str(error) == "AI response was cut off":
                    code = "output_truncated"
                attempt.error = code
                span.set_status(Status(StatusCode.ERROR, code))
                raise
            finally:
                attempt.duration_ms = int((time.monotonic() - started) * 1000)
                self.db.commit()
                event("model.call", run_id=self.run_id, step=step,
                      attempt_id=attempt.id, status=attempt.status,
                      duration_ms=attempt.duration_ms)

    def embed(self, texts, model):
        if not texts:
            raise ValueError("At least one embedding input is required")
        if len(texts) > 32:
            vectors = []
            for offset in range(0, len(texts), 32):
                vectors.extend(self.embed(texts[offset:offset + 32], model))
            if len({len(vector) for vector in vectors}) != 1:
                raise ValueError("Embedding dimensions changed between batches")
            return vectors
        config = self.account.config or {}
        attempt = StudioAttempt(run_id=self.run_id, operation_id=str(uuid.uuid4()),
                                step="embedding", model=model)
        self.db.add(attempt)
        self.db.commit()
        started = time.monotonic()
        with trace.get_tracer(__name__).start_as_current_span("embedding.call", record_exception=False, set_status_on_exception=False) as span:
            span.set_attribute("openinference.span.kind", "EMBEDDING")
            span.set_attribute("studio.run_id", self.run_id)
            span.set_attribute("embedding.model_name", model)
            try:
                response = requests.post(
                    (config.get("base_url") or DEFAULT_AI_BASE_URL).rstrip("/") + "/embeddings",
                    headers={"Authorization": "Bearer " + (config.get("api_key") or "")},
                    json={"model": model, "input": texts}, timeout=120,
                )
                response.raise_for_status()
                data = response.json()
                attempt.usage = data.get("usage") or None
                items = data["data"]
                if any("index" in item for item in items):
                    # Some Gemini bridges omit the zero index while retaining later indices.
                    indexed = [
                        {**item, "index": item.get("index", position)}
                        for position, item in enumerate(items)
                    ]
                    if {item["index"] for item in indexed} != set(range(len(texts))):
                        raise ValueError("Embedding indices do not match requested inputs")
                    items = sorted(indexed, key=lambda item: item["index"])
                vectors = np.asarray([item["embedding"] for item in items], dtype=np.float32)
                if vectors.ndim != 2 or len(vectors) != len(texts) or not np.isfinite(vectors).all():
                    raise ValueError("Embedding provider returned invalid vectors")
                norms = np.linalg.norm(vectors, axis=1, keepdims=True)
                if np.any(norms == 0):
                    raise ValueError("Embedding provider returned zero vectors")
                attempt.status = "completed"
                return (vectors / norms).tolist()
            except Exception:
                attempt.status = "failed"
                attempt.error = "embedding_provider_error"
                span.set_status(Status(StatusCode.ERROR, "embedding_provider_error"))
                raise
            finally:
                attempt.duration_ms = int((time.monotonic() - started) * 1000)
                self.db.commit()
                event("embedding.call", run_id=self.run_id, attempt_id=attempt.id,
                      status=attempt.status, duration_ms=attempt.duration_ms)
