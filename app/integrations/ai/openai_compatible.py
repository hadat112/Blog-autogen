from app.domain.translation_settings import normalize_translation_chars, DEFAULT_TRANSLATION_CHARS
from app.domain.translation_prompts import build_translation_messages
import json
import os
import re
import time
import random
import math
import logging
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from .quota import quota_identity, normalize_concurrency
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from html.parser import HTMLParser

import requests

from .base import BaseAI
from .scheduler import ai_request_scheduler


REQUIRED_STORY_KEYS = ("title", "content", "caption", "image_prompt")
REQUIRED_ARTICLE_KEYS = ("title", "content", "caption", "image_url")
CINEMATIC_NATURALISM_STYLE_PROMPT = (
    "Naturalistic high-key daylight lighting, vivid and clean color palette, neutral white balance, "
    "realistic skin tones with zero color tint, sharp clarity, 8k professional photography, "
    "shot on full-frame sensor for authentic color reproduction, no moody color grading, "
    "no teal-orange look, no heavy shadows, no dramatic dark tone."
)
TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
DEFAULT_AI_REQUEST_TIMEOUT = 300
AI_MAX_ATTEMPTS = 2
TRANSLATION_MAX_RETRIES = 4
TRANSLATION_RETRY_DELAYS = (2, 5, 10)
TRANSLATION_TEMPERATURE = 0.2
CHUNKED_ARTICLE_THRESHOLD = 8000
TRANSLATION_CHUNK_SIZE = DEFAULT_TRANSLATION_CHARS
TRANSLATION_CONTEXT_PARAGRAPHS = 1
TRANSLATION_MODES = {"sequential", "parallel"}
DEFAULT_TRANSLATION_MODE = "sequential"
DEFAULT_TRANSLATION_MAX_CONCURRENCY = 2


class AIEmptyResponseError(ValueError):
    def __init__(self, usage, model, finish_reason):
        super().__init__("AI returned an empty message")
        self.usage = usage
        self.model = model
        self.finish_reason = finish_reason


@dataclass(frozen=True)
class AITextResult:
    content: str
    model: str
    finish_reason: str | None
    usage: dict
TRANSLATION_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"(?:sure|certainly|of course)[,!.:\s-]+|"
    r"(?:here(?:'s| is)?\s+(?:the\s+)?(?:translation|translated text)[.:]\s*)|"
    r"(?:(?:translation|translated text|bản dịch)\s*:)\s*"
    r")",
    re.IGNORECASE,
)
def _build_styled_image_prompt(image_prompt: str) -> str:
    base_prompt = (image_prompt or "").strip()
    if base_prompt:
        return f"{base_prompt}\n\n{CINEMATIC_NATURALISM_STYLE_PROMPT}"
    return CINEMATIC_NATURALISM_STYLE_PROMPT


def _normalize_ai_request_timeout(value) -> int:
    try:
        timeout = int(value)
    except (TypeError, ValueError):
        timeout = DEFAULT_AI_REQUEST_TIMEOUT
    return max(30, min(timeout, 900))


def _get_ai_request_timeout(default_timeout: int = DEFAULT_AI_REQUEST_TIMEOUT) -> int:
    raw_timeout = os.getenv("AI_REQUEST_TIMEOUT")
    if not raw_timeout:
        return _normalize_ai_request_timeout(default_timeout)

    try:
        timeout = int(raw_timeout)
    except ValueError:
        return _normalize_ai_request_timeout(default_timeout)

    return _normalize_ai_request_timeout(timeout)


def _clean_translation_output(text: str) -> str:
    cleaned = (text or "").strip()
    fenced = re.fullmatch(r"```(?:\w+)?\s*(.*?)\s*```", cleaned, re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()

    previous = None
    while previous != cleaned:
        previous = cleaned
        cleaned = TRANSLATION_PREFIX_RE.sub("", cleaned).strip()

    return cleaned


def _paragraphs(text: str):
    return [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]


def _escape_newlines_inside_json_strings(text: str) -> str:
    result = []
    in_string = False
    escaped = False

    for ch in text:
        if ch == '"' and not escaped:
            in_string = not in_string
            result.append(ch)
            continue

        if in_string and ch == '\n':
            result.append('\\n')
            escaped = False
            continue

        result.append(ch)

        if ch == '\\' and not escaped:
            escaped = True
        else:
            escaped = False

    return ''.join(result)


def _repair_concatenated_json_strings(text: str) -> str:
    return re.sub(r'"\s*\+\s*"', '', text)


def _has_required_article_keys(value) -> bool:
    return isinstance(value, dict) and all(k in value for k in REQUIRED_ARTICLE_KEYS)


def _parse_article_json(content_str: str) -> dict:
    last_error = None

    try:
        parsed = _parse_json_candidate(content_str)
        if _has_required_article_keys(parsed):
            return parsed
    except Exception as e:
        last_error = e

    fenced = re.search(r'```(?:json)?\s*(.*?)\s*```', content_str, re.DOTALL | re.IGNORECASE)
    if fenced:
        try:
            parsed = _parse_json_candidate(fenced.group(1))
            if _has_required_article_keys(parsed):
                return parsed
        except Exception as e:
            last_error = e

    sliced = _extract_first_balanced_json_object(content_str)
    if sliced:
        try:
            parsed = _parse_json_candidate(sliced)
            if _has_required_article_keys(parsed):
                return parsed
        except Exception as e:
            last_error = e

    if last_error:
        raise last_error
    raise ValueError("Failed to parse article JSON from model output.")


class _CleanArticleExtractor(HTMLParser):
    CONTENT_TAGS = {"p", "h2", "h3", "figcaption"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.current_tag = None
        self.current_parts = []
        self.blocks = []
        self.h1_values = []
        self.meta = {}
        self.images = []

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == "meta":
            name = attrs_dict.get("name") or attrs_dict.get("property")
            content = attrs_dict.get("content")
            if name and content:
                self.meta[name.lower()] = content
            return
        if tag == "img" and attrs_dict.get("src"):
            self.images.append(attrs_dict["src"])
            return
        if tag == "h1" or tag in self.CONTENT_TAGS:
            self.current_tag = tag
            self.current_parts = []

    def handle_endtag(self, tag):
        if tag != self.current_tag:
            return

        text = " ".join(" ".join(self.current_parts).split())
        if text:
            if tag == "h1":
                self.h1_values.append(text)
            else:
                self.blocks.append(text)

        self.current_tag = None
        self.current_parts = []

    def handle_data(self, data):
        if self.current_tag:
            text = " ".join(data.split())
            if text:
                self.current_parts.append(text)


def _extract_article_fields_locally(clean_html: str) -> dict:
    parser = _CleanArticleExtractor()
    parser.feed(clean_html or "")

    title = (
        parser.meta.get("og:title")
        or parser.meta.get("twitter:title")
        or (parser.h1_values[0] if parser.h1_values else "")
    )
    image_url = (
        parser.meta.get("og:image")
        or parser.meta.get("twitter:image")
        or (parser.images[0] if parser.images else "")
    )

    seen = set()
    blocks = []
    normalized_title = " ".join(title.split()).lower()
    for block in parser.blocks:
        normalized = " ".join(block.split())
        if len(normalized) < 20:
            continue
        lowered = normalized.lower()
        if lowered == normalized_title or lowered in seen:
            continue
        seen.add(lowered)
        blocks.append(normalized)

    content = "\n\n".join(blocks).strip()
    if not title or not content:
        text = re.sub(r"<[^>]+>", " ", clean_html or "")
        text = unescape(" ".join(text.split()))
        if not title:
            title = text[:180].strip()
        if not content:
            content = text

    return {
        "title": title.strip(),
        "content": content.strip(),
        "image_url": image_url.strip(),
    }


def _split_text_chunks(text: str, max_chars: int = TRANSLATION_CHUNK_SIZE):
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]
    chunks = []
    current = ""

    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            for start in range(0, len(paragraph), max_chars):
                chunks.append(paragraph[start:start + max_chars].strip())
            continue

        candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
        if len(candidate) > max_chars and current:
            chunks.append(current.strip())
            current = paragraph
        else:
            current = candidate

    if current:
        chunks.append(current.strip())

    return chunks


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _tail_paragraph_context(text: str, count: int = TRANSLATION_CONTEXT_PARAGRAPHS):
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]
    return "\n\n".join(paragraphs[-count:]).strip()


def _normalize_translation_mode(value) -> str:
    mode = str(value or DEFAULT_TRANSLATION_MODE).strip().lower()
    return mode if mode in TRANSLATION_MODES else DEFAULT_TRANSLATION_MODE


def _normalize_translation_max_concurrency(value) -> int:
    try:
        concurrency = int(value)
    except (TypeError, ValueError):
        concurrency = DEFAULT_TRANSLATION_MAX_CONCURRENCY
    return max(1, min(concurrency, 8))


def _normalize_translation_chunk_size(value) -> int:
    return normalize_translation_chars(value)


def _format_seconds(seconds: float) -> str:
    return f"{seconds:.2f}s"


def _has_required_story_keys(value) -> bool:
    return isinstance(value, dict) and all(k in value for k in REQUIRED_STORY_KEYS)


def _extract_first_balanced_json_object(text: str):
    start = text.find('{')
    if start == -1:
        return None

    in_string = False
    escaped = False
    depth = 0

    for i in range(start, len(text)):
        ch = text[i]

        if ch == '"' and not escaped:
            in_string = not in_string

        if not in_string:
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]

        if ch == '\\' and not escaped:
            escaped = True
        else:
            escaped = False

    return None


def _extract_between_markers(text: str, start_marker: str, end_markers):
    start = text.find(start_marker)
    if start == -1:
        return None
    start += len(start_marker)

    end_positions = []
    for marker in end_markers:
        idx = text.find(marker, start)
        if idx != -1:
            end_positions.append(idx)

    if end_positions:
        return text[start:min(end_positions)]

    return text[start:]


def _extract_story_fields_with_regex(text: str):
    found = {}

    pattern_normal = re.compile(
        r'"(?P<key>title|content|caption|image_prompt)"\s*:\s*"(?P<value>(?:\\.|[^"\\])*)"',
        re.DOTALL,
    )
    pattern_escaped = re.compile(
        r'\\"(?P<key>title|content|caption|image_prompt)\\"\s*:\s*\\"(?P<value>(?:\\\\.|[^\\"])*)\\"',
        re.DOTALL,
    )

    for pattern in (pattern_normal, pattern_escaped):
        for match in pattern.finditer(text):
            key = match.group("key")
            value = match.group("value")
            value = value.replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\')
            found[key] = value

    if "title" not in found:
        v = _extract_between_markers(text, '"title": "', ['",\n "content"'])
        if v is not None:
            found["title"] = v

    if "content" not in found:
        v = _extract_between_markers(text, '"content": "', ['",\n "caption"', '\\",\\n \\"caption\\"'])
        if v is not None:
            found["content"] = v

    if "caption" not in found:
        v = _extract_between_markers(text, '"caption": "', ['",\n "image_prompt"', '\\",\\n \\"image_prompt\\"'])
        if v is not None:
            found["caption"] = v

    if "image_prompt" not in found:
        v = _extract_between_markers(text, '"image_prompt": "', ['"\n}', '"}'])
        if v is None:
            v = _extract_between_markers(text, '\\"image_prompt\\": \\"', ['\\"\\n}', '\\"}'])
        if v is not None:
            found["image_prompt"] = v

    for key, value in list(found.items()):
        value = value.replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\').strip()
        if value.endswith('"'):
            value = value[:-1]
        found[key] = value

    if _has_required_story_keys(found):
        return found
    return None


def _parse_json_candidate(candidate: str):
    candidates = [
        candidate,
        _escape_newlines_inside_json_strings(candidate),
        _repair_concatenated_json_strings(candidate),
        _escape_newlines_inside_json_strings(_repair_concatenated_json_strings(candidate)),
    ]

    last_error = None
    for value in candidates:
        try:
            return json.loads(value)
        except json.JSONDecodeError as e:
            last_error = e

    raise last_error


def _parse_story_json(content_str: str) -> dict:
    last_error = None

    try:
        parsed = _parse_json_candidate(content_str)
        if _has_required_story_keys(parsed):
            return parsed
    except Exception as e:
        last_error = e

    fenced = re.search(r'```(?:json)?\s*(.*?)\s*```', content_str, re.DOTALL | re.IGNORECASE)
    if fenced:
        try:
            parsed = _parse_json_candidate(fenced.group(1))
            if _has_required_story_keys(parsed):
                return parsed
        except Exception as e:
            last_error = e

    sliced = _extract_first_balanced_json_object(content_str)
    if sliced:
        try:
            parsed = _parse_json_candidate(sliced)
            if _has_required_story_keys(parsed):
                return parsed
        except Exception as e:
            last_error = e

    extracted = _extract_story_fields_with_regex(content_str)
    if extracted:
        return extracted

    if last_error:
        raise last_error
    raise ValueError("Failed to parse story JSON from model output.")


class OpenAICompatibleAIClient(BaseAI):
    def __init__(
        self,
        api_key,
        text_model,
        image_model,
        base_url="http://localhost:20128/v1",
        fallback_text_model=None,
        translation_mode=DEFAULT_TRANSLATION_MODE,
        translation_max_concurrency=DEFAULT_TRANSLATION_MAX_CONCURRENCY,
        ai_request_timeout=DEFAULT_AI_REQUEST_TIMEOUT,
        translation_chunk_size=TRANSLATION_CHUNK_SIZE,
        account_key=None,
        scheduler=None,
        max_concurrency=None,
        cancelled=None,
    ):
        self.api_key = api_key
        self.text_model = text_model
        self.image_model = image_model
        self.fallback_text_model = (fallback_text_model or "").strip() or None
        self.base_url = base_url.rstrip('/')
        self.translation_mode = _normalize_translation_mode(translation_mode)
        self.translation_max_concurrency = _normalize_translation_max_concurrency(
            translation_max_concurrency
        )
        self.ai_request_timeout = _normalize_ai_request_timeout(ai_request_timeout)
        self.translation_chunk_size = _normalize_translation_chunk_size(
            translation_chunk_size
        )
        self.account_key = quota_identity(self.base_url, self.api_key)
        self.max_concurrency = normalize_concurrency(max_concurrency if max_concurrency is not None else translation_max_concurrency)
        self.cancelled = cancelled
        self.request_progress = None
        self.recovery = None
        self.retry_transient = False
        self.scheduler = scheduler or ai_request_scheduler
        if account_key:
            self.scheduler.register_client(self.account_key, account_key, self.max_concurrency)

    @property
    def request_limit(self):
        return self.max_concurrency

    def _request_payload_for_attempt(self, data: dict, attempt: int) -> dict:
        if (
            attempt > 1
            and self.fallback_text_model
            and data.get("model") == self.text_model
            and self.fallback_text_model != self.text_model
        ):
            fallback_data = dict(data)
            fallback_data["model"] = self.fallback_text_model
            return fallback_data
        return data

    def _check_cancelled(self):
        if self.cancelled and self.cancelled():
            raise InterruptedError("AI request cancelled")

    def _retry_delay(self, response, attempt):
        value = response.headers.get("Retry-After") if response is not None else None
        if value:
            try:
                seconds = float(value)
                if math.isfinite(seconds):
                    return max(0, min(30, seconds))
            except (TypeError, ValueError):
                try:
                    return max(0, min(30, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()))
                except (ValueError, TypeError, OverflowError):
                    pass
        return min(30, 2 ** attempt + random.uniform(0, .25))

    def _request_notice(self, message):
        logging.getLogger(__name__).info("AI request: %s", message)
        if self.request_progress:
            self.request_progress(message)

    def _post_json(self, url, headers, data, *, allow_fallback=True, attempts=3, priority="foreground"):
        last_error = None
        budget = _get_ai_request_timeout(self.ai_request_timeout)
        deadline = time.monotonic() + budget
        for attempt in range(attempts):
            self._check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise requests.Timeout(f"AI request retry budget exhausted after {budget}s") from last_error
            response = None
            try:
                def waiting(state):
                    self._request_notice(f"Waiting for AI slot: active={state['active']}/{state['capacity']}, "
                                         f"queued={state['waiting']}, cooldown={state['cooldown_seconds']:.0f}s")
                with self.scheduler.permit(self.account_key, self.request_limit, priority, cancelled=self.cancelled,
                                           wait_timeout=remaining, on_wait=waiting):
                    self._check_cancelled()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise requests.Timeout(f"AI request retry budget exhausted after {budget}s")
                    self._request_notice(f"Calling AI (attempt {attempt + 1}/{attempts}, timeout {remaining:.0f}s)")
                    response = requests.post(url, headers=headers, json=self._request_payload_for_attempt(data, attempt + 1) if allow_fallback else data,
                                             timeout=remaining)
                    response.raise_for_status()
                self._check_cancelled()
                return response
            except requests.RequestException as exc:
                last_error = exc
                # Cancellation wins even on the final HTTP failure. It must not
                # create another retry/cooldown or mark a cancelled job failed.
                self._check_cancelled()
                status = getattr(response, "status_code", None)
                if status is not None and status not in TRANSIENT_STATUS_CODES:
                    raise
                delay = self._retry_delay(response, attempt)
                if status == 429:
                    self.scheduler.cooldown(self.account_key, delay)
                if attempt == attempts - 1:
                    raise
                if time.monotonic() + delay >= deadline:
                    raise requests.Timeout(f"AI request retry budget exhausted after {budget}s") from exc
                self._request_notice(f"AI attempt failed ({status or type(exc).__name__}); retrying in {delay:.1f}s")
                retry_at = time.monotonic() + delay
                while time.monotonic() < retry_at:
                    self._check_cancelled()
                    time.sleep(min(.1, max(0, retry_at - time.monotonic())))
        raise last_error

    def chat(
        self,
        messages,
        tools=None,
        *,
        priority="foreground",
        temperature=0.2,
        response_format=None,
    ):
        """Single-attempt chat request for new workflows."""
        if not isinstance(messages, list) or not messages:
            raise ValueError("At least one chat message is required")
        payload = {
            "model": self.text_model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if tools is not None:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if response_format is not None:
            payload["response_format"] = response_format
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response = self._post_json(f"{self.base_url}/chat/completions", headers, payload,
            allow_fallback=False, attempts=3 if self.retry_transient else 1, priority=priority)
        result = response.json()
        try:
            message = result["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("Unexpected AI response structure") from exc
        if result["choices"][0].get("finish_reason") in {"length", "max_tokens"}:
            raise ValueError("AI response was cut off by the model output limit")
        if not message.get("content") and not message.get("tool_calls"):
            raise ValueError("AI returned an empty message")
        return message

    def chat_with_meta(self, messages, *, priority="foreground", max_output_tokens=None, response_format=None, reasoning_effort=None, thinking=None) -> AITextResult:
        """Single-attempt plain-text chat, preserving completion metadata for validation."""
        if not isinstance(messages, list) or not messages:
            raise ValueError("At least one chat message is required")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {"model": self.text_model, "messages": messages, "temperature": 0.2, "stream": False}
        if max_output_tokens is not None:
            field = "max_completion_tokens" if str(self.text_model or "").startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")) else "max_tokens"
            payload[field] = max_output_tokens
        if response_format is not None:
            payload["response_format"] = response_format
        if reasoning_effort is not None:
            payload["reasoning_effort"] = reasoning_effort
        if thinking is not None:
            payload["thinking"] = thinking
        response = self._post_json(f"{self.base_url}/chat/completions", headers, payload,
            allow_fallback=False, attempts=1, priority=priority)
        data = response.json()
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("Unexpected AI response structure") from exc
        if not isinstance(content, str) or not content.strip():
            raise AIEmptyResponseError(data.get("usage") or {}, data.get("model") or self.text_model, choice.get("finish_reason"))
        return AITextResult(content, data.get("model") or self.text_model,
                            choice.get("finish_reason"), data.get("usage") or {})

    def _chat_text(self, prompt: str, system_prompt: str = None) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        data = {
            "model": self.text_model,
            "messages": messages,
            "temperature": TRANSLATION_TEMPERATURE,
            "stream": False
        }

        # Long chunks need an explicit output allowance; a server's small default
        # otherwise cuts every retry off at the same position. This is a ceiling,
        # not a request to generate extra text.
        budget = min(65536, max(4096, int(len(prompt) * 1.5) + 2048))
        field = "max_completion_tokens" if str(self.text_model or "").startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")) else "max_tokens"
        data[field] = budget
        response = self._post_json(url, headers, data, allow_fallback=False)
        result = response.json()
        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise ValueError(f"Unexpected AI response structure: {result}")
        if result["choices"][0].get("finish_reason") in {"length", "max_tokens"}:
            raise ValueError("Translation was cut off by the model output limit; retry this stage")
        if not content:
            raise ValueError("AI returned empty content.")
        return content.strip()

    def _translate_text(self, text, language, *, article_title="", previous_translation_context="", previous_source_context=""):
        system_prompt, prompt = build_translation_messages(
            text, language, article_title=article_title,
            previous_translation_context=previous_translation_context,
            previous_source_context=previous_source_context,
        )
        return _clean_translation_output(self._chat_text(prompt, system_prompt=system_prompt))

    def _translate_text_with_retry(self, *args, **kwargs):
        self._check_cancelled()
        return self._translate_text(*args, **kwargs)

    def _extract_article_chunked(self, clean_html: str, article_url: str, language: str) -> dict:
        fields = _extract_article_fields_locally(clean_html)
        if not fields["title"] or not fields["content"]:
            raise ValueError("Failed to extract article text locally before chunked localization.")

        return self.translate_article_fields(
            fields["title"],
            fields["content"],
            fields["image_url"],
            language,
        )

    def translate_article_fields(
        self,
        title: str,
        content: str,
        image_url: str = "",
        language: str = "Ukrainian",
        progress_callback=None,
    ) -> dict:
        if progress_callback:
            progress_callback("Translating title")
        translated_title = self.translate_title(title, language)
        chunks = self.recovery.get("translation:chunks") if self.recovery else None
        if chunks is None:
            chunks = _split_text_chunks(content, max_chars=self.translation_chunk_size)
            if self.recovery:
                self.recovery.save("translation:chunks", chunks)
        total_words = _word_count(content)
        translated_chunks = self._translate_chunks(
            chunks,
            language,
            translated_title,
            total_words,
            progress_callback,
        )

        return {
            "title": translated_title,
            "content": "\n\n".join(translated_chunks).strip(),
            "caption": "",
            "image_url": (image_url or "").strip(),
        }

    def translate_title(self, title: str, language: str) -> str:
        """Translate a headline directly, preserving its meaning and structure."""
        saved = self.recovery.get("title") if self.recovery else None
        if saved is not None:
            return saved
        value = self._translate_text_with_retry(title, language, article_title=title)
        if not value or not value.strip():
            raise ValueError("AI returned an empty translated title")
        if self.recovery:
            self.recovery.save("title", value)
        return value

    def _cached_translation(self, index, chunk, language, **kwargs):
        key = f"translation:chunk:{index}"
        saved = self.recovery.get(key) if self.recovery else None
        if saved is not None:
            return saved
        value = self._translate_text_with_retry(chunk, language, **kwargs)
        if not value or not value.strip():
            raise ValueError("AI returned an empty translated chunk")
        if self.recovery:
            self.recovery.save(key, value)
        return value

    def _translate_chunks_sequential(
        self,
        chunks,
        language: str,
        translated_title: str,
        total_words: int,
        progress_callback=None,
    ):
        translated_chunks = []
        previous_translation_context = ""
        translated_words = 0
        for index, chunk in enumerate(chunks, start=1):
            started_at = time.monotonic()
            if progress_callback:
                progress_callback(
                    f"Step 2: chunk{index} start ({_word_count(chunk)} words)"
                )
            translated_chunk = self._cached_translation(
                index - 1, chunk,
                language,
                article_title=translated_title,
                previous_translation_context=previous_translation_context,
            )
            translated_chunks.append(translated_chunk)
            previous_translation_context = _tail_paragraph_context(translated_chunk)
            translated_words += _word_count(chunk)

            if progress_callback and total_words:
                percent = min(100, round((translated_words / total_words) * 100))
                elapsed = _format_seconds(time.monotonic() - started_at)
                progress_callback(
                    f"Step 2: chunk{index} done in {elapsed} {percent}% ({translated_words}/{total_words} words)"
                )

        return translated_chunks

    def _translate_chunk_parallel_job(self, index: int, chunk: str, language: str, translated_title: str, previous_source_context: str):
        translated_chunk = self._cached_translation(
            index - 1, chunk,
            language,
            article_title=translated_title,
            previous_source_context=previous_source_context,
        )
        return index, translated_chunk

    def _translate_chunks_parallel(
        self,
        chunks,
        language: str,
        translated_title: str,
        total_words: int,
        progress_callback=None,
    ):
        translated_chunks = [None] * len(chunks)
        completed_words = 0
        max_workers = min(self.translation_max_concurrency, len(chunks))

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for index, chunk in enumerate(chunks, start=1):
                previous_source_context = _tail_paragraph_context(chunks[index - 2]) if index > 1 else ""
                if progress_callback:
                    progress_callback(
                        f"Step 2: chunk{index} start ({_word_count(chunk)} words)"
                    )
                started_at = time.monotonic()
                future = executor.submit(
                    self._translate_chunk_parallel_job,
                    index,
                    chunk,
                    language,
                    translated_title,
                    previous_source_context,
                )
                futures[future] = (index, chunk, started_at)

            for future in as_completed(futures):
                index, chunk, started_at = futures[future]
                result_index, translated_chunk = future.result()
                translated_chunks[result_index - 1] = translated_chunk
                completed_words += _word_count(chunk)

                if progress_callback and total_words:
                    percent = min(100, round((completed_words / total_words) * 100))
                    elapsed = _format_seconds(time.monotonic() - started_at)
                    progress_callback(
                        f"Step 2: chunk{index} done in {elapsed} {percent}% ({completed_words}/{total_words} words)"
                    )

        return translated_chunks

    def _translate_chunks(
        self,
        chunks,
        language: str,
        translated_title: str,
        total_words: int,
        progress_callback=None,
    ):
        if self.translation_mode != "parallel" or len(chunks) <= 1 or self.translation_max_concurrency <= 1:
            return self._translate_chunks_sequential(
                chunks,
                language,
                translated_title,
                total_words,
                progress_callback,
            )

        return self._translate_chunks_parallel(
            chunks,
            language,
            translated_title,
            total_words,
            progress_callback,
        )

    def generate_story(self, prompt: str) -> dict:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        system_prompt = (
            "You are a creative writer. Generate a story based on the user's prompt. "
            "Obey the user's mandatory target-language requirement for every reader-facing field. "
            "Do not switch to English or another language in title, content, caption, or caption CTA. "
            "Respond ONLY with a JSON object containing these keys: "
            "'title', 'content', 'caption', 'image_prompt'. "
            "The 'image_prompt' should be a descriptive prompt for an AI image generator."
        )
        data = {
            "model": self.text_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            "response_format": {"type": "json_object"},
            "stream": False
        }

        response = self._post_json(url, headers, data)

        try:
            result = response.json()
        except Exception:
            raise ValueError(f"AI API returned non-JSON response: {response.text}")

        try:
            content_str = result['choices'][0]['message']['content']
            if not content_str:
                raise ValueError("AI returned empty content.")
            return _parse_story_json(content_str)
        except (KeyError, IndexError):
            raise ValueError(f"Unexpected AI response structure: {result}")
        except Exception:
            raise ValueError(f"Failed to parse AI response as JSON. Raw content: {content_str}")

    def extract_article(self, clean_html: str, article_url: str, language: str = "Ukrainian") -> dict:
        if len(clean_html or "") > CHUNKED_ARTICLE_THRESHOLD:
            return self._extract_article_chunked(clean_html, article_url, language)

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        prompt = (
            "Extract a publish-ready article from the cleaned HTML below. "
            f"The mandatory target language is exactly: {language}. "
            f"Write every ordinary reader-facing word in title, content, caption, and caption CTA in {language} only. "
            "Do not normalize, replace, reinterpret, or substitute the supplied target language, and do not switch "
            "to English or any other language. "
            "Return ONLY a JSON object with keys: title, content, caption, image_url. "
            "title must be plain text. content must be the full article body suitable for WordPress. "
            "caption must be 300-500 words, cut from the article content itself, read like a continuous excerpt, "
            "end at a suspenseful cliffhanger before the resolution, and append a localized call-to-action meaning "
            "read more in the comments below. Do not summarize the article in caption. "
            "image_url must be the best absolute article image URL, or an empty string if none exists. "
            f"Before returning JSON, verify that title, content, caption, and the caption CTA are entirely in {language}.\n\n"
            f"URL: {article_url}\n\nCLEAN_HTML:\n{clean_html}"
        )
        data = {
            "model": self.text_model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "stream": False
        }

        response = self._post_json(url, headers, data)

        try:
            result = response.json()
            content_str = result['choices'][0]['message']['content']
            if not content_str:
                raise ValueError("AI returned empty content.")
            return _parse_article_json(content_str)
        except (KeyError, IndexError):
            raise ValueError(f"Unexpected AI response structure: {result}")
        except Exception:
            raise ValueError(f"Failed to parse AI article response as JSON. Raw content: {content_str}")

    def generate_image(self, image_prompt: str) -> str:
        url = f"{self.base_url}/images/generations"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        final_prompt = _build_styled_image_prompt(image_prompt)
        data = {
            "model": self.image_model,
            "prompt": final_prompt,
            "n": 1,
            "size": "auto",
            "quality": "auto",
            "background": "auto",
            "image_detail": "high",
            "output_format": "png"
        }

        response = self._post_json(url, headers, data)
        result = response.json()

        return result['data'][0]['url']
