# Story Autogen Local MCP Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a lightweight local Python MCP server (`mcp_server/`) over `stdio` that wraps the running Story Autogen FastAPI backend (`localhost:8000`) with 17 token-efficient tools covering Discovery, Article V1/V2 workflows, and Story Studio.

**Architecture:** `mcp_server/` uses the official Python `mcp` SDK (`FastMCP`) and `httpx.AsyncClient` to call existing FastAPI endpoints without modifying `app/` or `studio_worker/`. A dedicated `projections.py` layer enforces strict secret redaction and compact metadata responses (never dumping 3,000-word bodies or raw logs by default), and `waiter.py` handles server-side polling when `wait=True` to eliminate multi-turn agent polling.

**Tech Stack:** Python 3.11, `mcp>=1.2.0` (`FastMCP`), `httpx>=0.27.0`, `pytest`

## Global Constraints

- Design spec: `docs/superpowers/specs/2026-12-28-story-autogen-mcp-design.md`
- Python version: `>=3.11,<3.12` (managed with `uv`)
- Transport: `stdio` only; **never** write logs or `print()` output to `stdout` (all diagnostics to `stderr`)
- Zero modifications to `app/` or `studio_worker/`
- Strict secret redaction via field whitelisting: never expose `api_key`, `password`, `app_password`, `token`, `access_token`, `bot_token`, or raw `Account.config`
- Normalized error shape on failure: `{"ok": False, "error_code": ..., "message": ...}`
- All 17 tools must be covered by unit tests using `httpx.MockTransport` (no live server or network calls)

---

## File Structure

- Modify: `pyproject.toml` — add `mcp>=1.2.0`, `httpx>=0.27.0`, include `mcp_server*`
- Create: `mcp_server/__init__.py`
- Create: `mcp_server/config.py` — `McpConfig` loaded from env vars
- Create: `mcp_server/client.py` — `StoryAutogenClient` + `McpApiError` + normalized error mapping
- Create: `mcp_server/projections.py` — secret redaction, compact projections, Studio section extractor
- Create: `mcp_server/waiter.py` — async server-side polling helper (`wait_until`)
- Create: `mcp_server/tools/__init__.py`
- Create: `mcp_server/tools/discovery.py` — 4 Discovery tools
- Create: `mcp_server/tools/articles.py` — 5 Article V1/V2 tools
- Create: `mcp_server/tools/studio.py` — 8 Story Studio tools
- Create: `mcp_server/server.py` — `create_server()` assembling `FastMCP("story-autogen")`
- Create: `mcp_server/__main__.py` — `python -m mcp_server` stdio entrypoint
- Create: `tests/mcp_server/test_client.py`
- Create: `tests/mcp_server/test_projections.py`
- Create: `tests/mcp_server/test_waiter.py`
- Create: `tests/mcp_server/test_discovery_and_articles.py`
- Create: `tests/mcp_server/test_studio_tools.py`
- Create: `tests/mcp_server/test_server_smoke.py`

---

### Task 1: Packaging, Config & Normalized HTTP Client

**Files:**
- Modify: `pyproject.toml`
- Create: `mcp_server/__init__.py`
- Create: `mcp_server/config.py`
- Create: `mcp_server/client.py`
- Test: `tests/mcp_server/test_client.py`

**Interfaces:**
- Consumes: none
- Produces:
  - `McpConfig(api_url: str, http_timeout: float, wait_timeout: float, poll_interval: float)` with `McpConfig.from_env() -> McpConfig`
  - `McpApiError(error_code: str, message: str, status_code: int | None = None)` with `.to_dict() -> dict[str, Any]`
  - `StoryAutogenClient(config: McpConfig, transport: httpx.AsyncBaseTransport | None = None)` with async methods:
    - `get(path: str, params: dict | None = None) -> Any`
    - `post_json(path: str, payload: dict | None = None) -> Any`
    - `post_form(path: str, data: dict[str, str]) -> Any`

- [ ] **Step 1: Update `pyproject.toml` dependencies and package discovery**

Edit `pyproject.toml` so `[project].dependencies` includes `"mcp>=1.2.0"` and `"httpx>=0.27.0"` (removing duplicate `"httpx"` from `[project.optional-dependencies].dev`), and `[tool.setuptools.packages.find]` has `include = ["app*", "studio_worker*", "mcp_server*"]`.

Run: `uv sync`
Expected: resolves and installs `mcp` and `httpx` cleanly in `.venv`.

- [ ] **Step 2: Write the failing tests for config and client**

Create `tests/mcp_server/test_client.py`:

```python
import asyncio
import httpx
import pytest

from mcp_server.config import McpConfig
from mcp_server.client import McpApiError, StoryAutogenClient


def test_config_from_env_defaults(monkeypatch):
    for key in (
        "STORY_AUTOGEN_API_URL",
        "STORY_AUTOGEN_HTTP_TIMEOUT",
        "STORY_AUTOGEN_WAIT_TIMEOUT",
        "STORY_AUTOGEN_POLL_INTERVAL",
    ):
        monkeypatch.delenv(key, raising=False)

    cfg = McpConfig.from_env()
    assert cfg.api_url == "http://127.0.0.1:8000"
    assert cfg.http_timeout == 30.0
    assert cfg.wait_timeout == 180.0
    assert cfg.poll_interval == 3.0


def test_config_from_env_overrides(monkeypatch):
    monkeypatch.setenv("STORY_AUTOGEN_API_URL", "http://127.0.0.1:9000/")
    monkeypatch.setenv("STORY_AUTOGEN_HTTP_TIMEOUT", "15")
    monkeypatch.setenv("STORY_AUTOGEN_WAIT_TIMEOUT", "120")
    monkeypatch.setenv("STORY_AUTOGEN_POLL_INTERVAL", "1.5")

    cfg = McpConfig.from_env()
    assert cfg.api_url == "http://127.0.0.1:9000"
    assert cfg.http_timeout == 15.0
    assert cfg.wait_timeout == 120.0
    assert cfg.poll_interval == 1.5


def test_client_get_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/pipelines"
        return httpx.Response(200, json=[{"id": "p1"}])

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    result = asyncio.run(client.get("/pipelines"))
    assert result == [{"id": "p1"}]


def test_client_backend_offline():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    with pytest.raises(McpApiError) as exc_info:
        asyncio.run(client.get("/"))
    assert exc_info.value.error_code == "backend_offline"
    assert "dev.sh" in exc_info.value.message


def test_client_studio_worker_offline_503():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"code": "request_error", "message": "Studio worker is offline."},
        )

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    with pytest.raises(McpApiError) as exc_info:
        asyncio.run(client.post_json("/api/story-studio/runs", {"brief": "test"}))
    assert exc_info.value.error_code == "studio_worker_offline"


def test_client_conflict_409_preserves_code_and_message():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"code": "conflict", "message": "Build a narrative index first"},
        )

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    with pytest.raises(McpApiError) as exc_info:
        asyncio.run(client.post_json("/api/story-studio/runs", {"brief": "test"}))
    assert exc_info.value.to_dict() == {
        "ok": False,
        "error_code": "conflict",
        "message": "Build a narrative index first",
    }
```

- [ ] **Step 3: Run test to verify it fails**

Run: `uv run pytest tests/mcp_server/test_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mcp_server'`.

- [ ] **Step 4: Implement `mcp_server/__init__.py`, `mcp_server/config.py`, and `mcp_server/client.py`**

Create `mcp_server/__init__.py`:
```python
"""Local MCP server adapter for Story Autogen."""
```

Create `mcp_server/config.py`:
```python
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
        return value if value > 0 else default
    except ValueError:
        return default


@dataclass(frozen=True)
class McpConfig:
    api_url: str = "http://127.0.0.1:8000"
    http_timeout: float = 30.0
    wait_timeout: float = 180.0
    poll_interval: float = 3.0

    @classmethod
    def from_env(cls) -> "McpConfig":
        raw_url = os.getenv("STORY_AUTOGEN_API_URL", "http://127.0.0.1:8000").strip()
        api_url = (raw_url or "http://127.0.0.1:8000").rstrip("/")
        return cls(
            api_url=api_url,
            http_timeout=_env_float("STORY_AUTOGEN_HTTP_TIMEOUT", 30.0),
            wait_timeout=_env_float("STORY_AUTOGEN_WAIT_TIMEOUT", 180.0),
            poll_interval=_env_float("STORY_AUTOGEN_POLL_INTERVAL", 3.0),
        )
```

Create `mcp_server/client.py`:
```python
from __future__ import annotations

from typing import Any

import httpx

from mcp_server.config import McpConfig


_STATUS_TO_CODE = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "validation_error",
    502: "upstream_error",
}


class McpApiError(Exception):
    def __init__(self, error_code: str, message: str, status_code: int | None = None):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.error_code,
            "message": self.message,
        }


class StoryAutogenClient:
    def __init__(
        self,
        config: McpConfig,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.config = config
        self._transport = transport

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.config.api_url,
            timeout=self.config.http_timeout,
            transport=self._transport,
        )

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", path, params=params)

    async def post_json(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        return await self._request("POST", path, json=payload)

    async def post_form(self, path: str, data: dict[str, str]) -> Any:
        return await self._request("POST", path, data=data)

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            async with self._build_client() as client:
                response = await client.request(method, path, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise McpApiError(
                "backend_offline",
                f"Story Autogen backend is not running at {self.config.api_url}. "
                "Start it with ./dev.sh (or launch the Story Autogen app) and retry.",
            ) from exc
        except httpx.TimeoutException as exc:
            raise McpApiError(
                "upstream_error",
                f"Request to {path} timed out after {self.config.http_timeout}s.",
            ) from exc
        except httpx.HTTPError as exc:
            raise McpApiError("request_error", f"HTTP error calling {path}: {exc}") from exc

        if response.status_code >= 400:
            raise self._parse_error(path, response)

        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type:
            return response.json()
        return {"status": "ok", "status_code": response.status_code}

    def _parse_error(self, path: str, response: httpx.Response) -> McpApiError:
        body: dict[str, Any] = {}
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                body = parsed
        except ValueError:
            pass

        message = str(body.get("message") or body.get("detail") or response.reason_phrase or "Request failed")
        if response.status_code == 503 and path.startswith("/api/story-studio"):
            return McpApiError("studio_worker_offline", message, status_code=503)

        error_code = str(body.get("code") or _STATUS_TO_CODE.get(response.status_code, "request_error"))
        return McpApiError(error_code, message, status_code=response.status_code)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/mcp_server/test_client.py -v`
Expected: 6 PASSED.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml uv.lock mcp_server/__init__.py mcp_server/config.py mcp_server/client.py tests/mcp_server/test_client.py
git commit -m "feat(mcp): add config and normalized HTTP client"
```

---

### Task 2: Response Projections & Secret Redaction

**Files:**
- Create: `mcp_server/projections.py`
- Test: `tests/mcp_server/test_projections.py`

**Interfaces:**
- Consumes: none (pure Python dicts)
- Produces:
  - `project_account(raw: dict) -> dict`
  - `project_pipeline(raw: dict) -> dict`
  - `project_job(raw: dict, *, include_logs: bool = False) -> dict`
  - `project_studio_run_list_item(raw: dict) -> dict`
  - `project_studio_run(raw: dict) -> dict`
  - `extract_studio_section(raw: dict, *, section: str, version: int | None = None) -> dict`
  - `project_studio_distribution(raw: dict) -> dict`

- [ ] **Step 1: Write the failing tests for projections**

Create `tests/mcp_server/test_projections.py`:

```python
from mcp_server.projections import (
    extract_studio_section,
    project_account,
    project_job,
    project_pipeline,
    project_studio_distribution,
    project_studio_run,
)


def test_project_account_redacts_secrets_for_all_types():
    ai = project_account({
        "id": "a1",
        "name": "DeepSeek",
        "type": "ai",
        "config": {"api_key": "sk-secret", "text_model": "deepseek-chat", "base_url": "https://api.example.com"},
    })
    assert ai == {"id": "a1", "name": "DeepSeek", "type": "ai", "model": "deepseek-chat", "base_url": "https://api.example.com"}
    assert "sk-secret" not in str(ai)

    wp = project_account({
        "id": "w1",
        "name": "CZ Site",
        "type": "wp",
        "config": {"site_url": "https://site.cz", "username": "admin", "app_password": "secret-pw"},
    })
    assert wp == {"id": "w1", "name": "CZ Site", "type": "wp", "site_url": "https://site.cz"}
    assert "secret-pw" not in str(wp)

    fb = project_account({
        "id": "f1",
        "name": "FB Page",
        "type": "fb",
        "config": {"page_id": "12345", "access_token": "EAAB-secret"},
    })
    assert fb == {"id": "f1", "name": "FB Page", "type": "fb", "page_id": "12345"}

    tg = project_account({
        "id": "t1",
        "name": "TG Bot",
        "type": "tg",
        "config": {"chat_id": "-100999", "bot_token": "123:secret"},
    })
    assert tg == {"id": "t1", "name": "TG Bot", "type": "tg", "chat_id": "-100999"}


def test_project_pipeline_is_compact():
    raw = {
        "id": "p1",
        "name": "Czech News",
        "type": "article",
        "language": "Czech",
        "is_active": True,
        "wp_category_id": "12",
        "step_accounts": {"ai": "a1", "wp": "w1"},
        "settings": {"prompt": "Very long prompt " * 500},
    }
    projected = project_pipeline(raw)
    assert projected == {
        "id": "p1",
        "name": "Czech News",
        "type": "article",
        "language": "Czech",
        "is_active": True,
        "wp_category_id": "12",
        "channels": {"ai": True, "wp": True, "fb": False, "tg": False},
    }


def test_project_job_extracts_urls_and_caps_logs():
    raw = {
        "id": "j1",
        "status": "failed",
        "workflow_type": "article_v1",
        "pipeline_id": "p1",
        "pipeline_name": "Czech News",
        "current_step": "publish_wordpress",
        "progress": 80,
        "draft_id": "d1",
        "outputs": {
            "wordpress": {"url": "https://site.cz/post-1", "post_id": 42},
            "translated_content": "huge text " * 2000,
        },
        "logs": ["log 1", "log 2", "log 3", "x" * 400],
    }
    projected = project_job(raw)
    assert projected["published_urls"] == {"wordpress": "https://site.cz/post-1"}
    assert "translated_content" not in str(projected)
    assert len(projected["recent_logs"]) == 3
    assert len(projected["recent_logs"][-1]) <= 243


def test_project_studio_run_omits_full_body_and_section_reader_works():
    body_text = " ".join(["word"] * 2500)
    raw = {
        "id": "r1",
        "status": "awaiting_review",
        "step": "review",
        "draft_version": 2,
        "payload": {"brief": "A dramatic twist"},
        "error": None,
        "usage": {"calls": 3, "input_tokens": 1000, "output_tokens": 2000},
        "publication": None,
        "revisions": [
            {"version": 1, "content": {"title": "Old", "hook": "Old hook", "part_1": "Old hook p1", "part_2": "p2", "story": "Old hook p1\n\np2"}},
            {
                "version": 2,
                "content": {
                    "title": "My Story",
                    "hook": "Hook line.",
                    "part_1": "Hook line. Part one body.",
                    "part_2": body_text,
                    "story": f"Hook line. Part one body.\n\n{body_text}",
                },
            },
        ],
    }
    summary = project_studio_run(raw)
    assert summary["title"] == "My Story"
    assert summary["hook"] == "Hook line."
    assert summary["word_count"] > 2500
    assert summary["available_versions"] == [1, 2]
    assert body_text not in str(summary)

    part1 = extract_studio_section(raw, section="part1")
    assert part1["version"] == 2
    assert part1["content"] == "Hook line. Part one body."

    hook_v1 = extract_studio_section(raw, section="hook", version=1)
    assert hook_v1["content"] == "Old hook"


def test_project_studio_distribution_omits_translated_content_and_flags_unknown():
    raw = {
        "run_id": "r1",
        "draft_version": 2,
        "latest_version": 2,
        "source_title": "My Story",
        "translations": [
            {
                "id": "tr1",
                "language": "czech",
                "status": "ready",
                "model": "deepseek-chat",
                "content": {"story": "Very long czech translation " * 1000},
                "progress": {"source_words": 3000, "output_words": 2950},
                "error": None,
            }
        ],
        "deliveries": [
            {
                "id": "del1",
                "translation_id": "tr1",
                "pipeline_id": "p1",
                "pipeline_name": "Czech Site",
                "language": "Czech",
                "status": "unknown",
                "wp_post_id": None,
                "wp_url": None,
                "error": "Timeout after POST",
            }
        ],
    }
    projected = project_studio_distribution(raw)
    assert "Very long czech translation" not in str(projected)
    assert projected["translations"][0]["output_words"] == 2950
    assert projected["deliveries"][0]["needs_reconciliation"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/mcp_server/test_projections.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mcp_server.projections'`.

- [ ] **Step 3: Implement `mcp_server/projections.py`**

Create `mcp_server/projections.py`:
```python
from __future__ import annotations

from typing import Any


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _word_count(text: str) -> int:
    return len(text.split()) if text else 0


def project_account(raw: dict[str, Any]) -> dict[str, Any]:
    acc_type = str(raw.get("type") or "")
    config = raw.get("config") if isinstance(raw.get("config"), dict) else {}
    out: dict[str, Any] = {
        "id": raw.get("id"),
        "name": raw.get("name"),
        "type": acc_type,
    }
    if acc_type == "ai":
        out["model"] = config.get("text_model") or config.get("model")
        out["base_url"] = config.get("base_url")
    elif acc_type == "wp":
        out["site_url"] = config.get("site_url") or config.get("url")
    elif acc_type == "fb":
        out["page_id"] = config.get("page_id")
    elif acc_type == "tg":
        out["chat_id"] = config.get("chat_id")
    return out


def project_pipeline(raw: dict[str, Any]) -> dict[str, Any]:
    step_accounts = raw.get("step_accounts") if isinstance(raw.get("step_accounts"), dict) else {}
    return {
        "id": raw.get("id"),
        "name": raw.get("name"),
        "type": raw.get("type"),
        "language": raw.get("language"),
        "is_active": bool(raw.get("is_active", True)),
        "wp_category_id": raw.get("wp_category_id"),
        "channels": {
            "ai": bool(step_accounts.get("ai")),
            "wp": bool(step_accounts.get("wp")),
            "fb": bool(step_accounts.get("fb")),
            "tg": bool(step_accounts.get("tg")),
        },
    }


def _extract_published_urls(outputs: dict[str, Any]) -> dict[str, str]:
    urls: dict[str, str] = {}
    for channel in ("wordpress", "wp", "facebook", "fb", "telegram", "tg"):
        entry = outputs.get(channel)
        if isinstance(entry, dict):
            url = entry.get("url") or entry.get("link") or entry.get("post_url") or entry.get("wp_url")
            if url:
                key = {"wp": "wordpress", "fb": "facebook", "tg": "telegram"}.get(channel, channel)
                urls[key] = str(url)
    for direct_key, channel in (("wp_url", "wordpress"), ("post_url", "wordpress"), ("facebook_url", "facebook")):
        if outputs.get(direct_key) and channel not in urls:
            urls[channel] = str(outputs[direct_key])
    return urls


def _extract_job_error(raw: dict[str, Any]) -> str | None:
    if raw.get("error"):
        return _truncate(str(raw["error"]), 300)
    outputs = raw.get("outputs") if isinstance(raw.get("outputs"), dict) else {}
    if outputs.get("error"):
        return _truncate(str(outputs["error"]), 300)
    if raw.get("status") == "failed":
        logs = raw.get("logs") or []
        if logs:
            last = logs[-1]
            msg = last.get("message") if isinstance(last, dict) else str(last)
            return _truncate(str(msg), 300)
    return None


def project_job(raw: dict[str, Any], *, include_logs: bool = False) -> dict[str, Any]:
    outputs = raw.get("outputs") if isinstance(raw.get("outputs"), dict) else {}
    status = str(raw.get("status") or "")
    result: dict[str, Any] = {
        "job_id": raw.get("id"),
        "status": status,
        "workflow_type": raw.get("workflow_type"),
        "pipeline_id": raw.get("pipeline_id"),
        "pipeline_name": raw.get("pipeline_name"),
        "current_step": raw.get("current_step"),
        "progress": raw.get("progress", 0),
        "draft_id": raw.get("draft_id"),
        "published_urls": _extract_published_urls(outputs),
        "error": _extract_job_error(raw),
    }
    if include_logs or status == "failed":
        raw_logs = raw.get("logs") if isinstance(raw.get("logs"), list) else []
        recent = []
        for entry in raw_logs[-3:]:
            text = entry.get("message") if isinstance(entry, dict) else str(entry)
            recent.append(_truncate(str(text), 240))
        result["recent_logs"] = recent
    return result


def project_studio_run_list_item(raw: dict[str, Any]) -> dict[str, Any]:
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
    brief = str(payload.get("brief") or "")
    return {
        "run_id": raw.get("id"),
        "status": raw.get("status"),
        "step": raw.get("step"),
        "draft_version": raw.get("draft_version"),
        "brief_preview": _truncate(brief, 120),
        "error": raw.get("error"),
        "created_at": raw.get("created_at"),
    }


def _select_revision(raw: dict[str, Any], version: int | None = None) -> dict[str, Any] | None:
    revisions = raw.get("revisions") if isinstance(raw.get("revisions"), list) else []
    if not revisions:
        return None
    if version is not None:
        for rev in revisions:
            if rev.get("version") == version:
                return rev
        return None
    return max(revisions, key=lambda r: int(r.get("version") or 0))


def _revision_parts(content: dict[str, Any]) -> dict[str, str]:
    story = str(content.get("story") or "")
    hook = str(content.get("hook") or (story.split("\n\n")[0] if story else ""))
    part1 = str(content.get("part_1") or content.get("caption") or hook)
    part2 = str(content.get("part_2") or (story[len(part1):].lstrip("\n") if story.startswith(part1) else ""))
    return {
        "title": str(content.get("title") or ""),
        "hook": hook,
        "part1": part1,
        "part2": part2,
        "full": story,
    }


def project_studio_run(raw: dict[str, Any]) -> dict[str, Any]:
    revisions = raw.get("revisions") if isinstance(raw.get("revisions"), list) else []
    latest = _select_revision(raw)
    content = latest.get("content") if isinstance(latest, dict) and isinstance(latest.get("content"), dict) else {}
    parts = _revision_parts(content) if content else {"title": "", "hook": "", "part1": "", "part2": "", "full": ""}
    usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
    return {
        "run_id": raw.get("id"),
        "status": raw.get("status"),
        "step": raw.get("step"),
        "draft_version": raw.get("draft_version"),
        "title": parts["title"],
        "hook": parts["hook"],
        "word_count": _word_count(parts["full"]),
        "part1_words": _word_count(parts["part1"]),
        "part2_words": _word_count(parts["part2"]),
        "available_versions": [r.get("version") for r in revisions],
        "usage_summary": {
            "calls": usage.get("calls", 0),
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
        },
        "publication": raw.get("publication"),
        "error": raw.get("error"),
    }


def extract_studio_section(
    raw: dict[str, Any],
    *,
    section: str,
    version: int | None = None,
) -> dict[str, Any]:
    rev = _select_revision(raw, version=version)
    if rev is None or not isinstance(rev.get("content"), dict):
        return {
            "ok": False,
            "error_code": "not_found",
            "message": f"Revision version {version} not found for run {raw.get('id')}.",
        }
    parts = _revision_parts(rev["content"])
    if section not in ("hook", "part1", "part2", "full"):
        return {
            "ok": False,
            "error_code": "bad_request",
            "message": f"Unsupported section '{section}'. Use one of: hook, part1, part2, full.",
        }
    text = parts[section]
    return {
        "ok": True,
        "run_id": raw.get("id"),
        "version": rev.get("version"),
        "section": section,
        "title": parts["title"],
        "content": text,
        "word_count": _word_count(text),
    }


def project_studio_distribution(raw: dict[str, Any]) -> dict[str, Any]:
    translations = []
    for item in raw.get("translations") or []:
        progress = item.get("progress") if isinstance(item.get("progress"), dict) else {}
        translations.append({
            "id": item.get("id"),
            "language": item.get("language"),
            "status": item.get("status"),
            "model": item.get("model"),
            "source_words": progress.get("source_words", 0),
            "output_words": progress.get("output_words", 0),
            "error": item.get("error"),
        })

    deliveries = []
    for item in raw.get("deliveries") or []:
        status = str(item.get("status") or "")
        deliveries.append({
            "id": item.get("id"),
            "translation_id": item.get("translation_id"),
            "pipeline_id": item.get("pipeline_id"),
            "pipeline_name": item.get("pipeline_name"),
            "language": item.get("language"),
            "status": status,
            "post_id": item.get("wp_post_id"),
            "post_url": item.get("wp_url"),
            "error": item.get("error"),
            "needs_reconciliation": status in {"unknown", "publish_unknown"},
        })

    return {
        "run_id": raw.get("run_id"),
        "draft_version": raw.get("draft_version"),
        "latest_version": raw.get("latest_version"),
        "source_title": raw.get("source_title"),
        "translations": translations,
        "deliveries": deliveries,
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/mcp_server/test_projections.py -v`
Expected: 5 PASSED.

- [ ] **Step 5: Commit**

```bash
git add mcp_server/projections.py tests/mcp_server/test_projections.py
git commit -m "feat(mcp): add token-compact response projections and secret redaction"
```

---

### Task 3: Server-Side Waiter

**Files:**
- Create: `mcp_server/waiter.py`
- Test: `tests/mcp_server/test_waiter.py`

**Interfaces:**
- Consumes: none
- Produces:
  - `async def wait_until(fetch: Callable[[], Awaitable[T]], is_done: Callable[[T], bool], *, timeout_seconds: float, poll_interval: float) -> tuple[T, bool]` (returns `(latest_snapshot, timed_out)`)

- [ ] **Step 1: Write the failing tests for waiter**

Create `tests/mcp_server/test_waiter.py`:

```python
import asyncio

from mcp_server.waiter import wait_until


def test_wait_until_returns_immediately_when_done():
    calls = 0

    async def fetch():
        nonlocal calls
        calls += 1
        return {"status": "success"}

    result, timed_out = asyncio.run(
        wait_until(fetch, lambda s: s["status"] == "success", timeout_seconds=5, poll_interval=0.01)
    )
    assert result == {"status": "success"}
    assert timed_out is False
    assert calls == 1


def test_wait_until_polls_until_terminal():
    states = [{"status": "queued"}, {"status": "running"}, {"status": "success"}]

    async def fetch():
        return states.pop(0)

    result, timed_out = asyncio.run(
        wait_until(fetch, lambda s: s["status"] == "success", timeout_seconds=5, poll_interval=0.01)
    )
    assert result == {"status": "success"}
    assert timed_out is False


def test_wait_until_times_out_without_cancelling():
    async def fetch():
        return {"status": "running", "progress": 40}

    result, timed_out = asyncio.run(
        wait_until(fetch, lambda s: s["status"] == "success", timeout_seconds=0.04, poll_interval=0.015)
    )
    assert result == {"status": "running", "progress": 40}
    assert timed_out is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/mcp_server/test_waiter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mcp_server.waiter'`.

- [ ] **Step 3: Implement `mcp_server/waiter.py`**

Create `mcp_server/waiter.py`:
```python
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")

MAX_WAIT_SECONDS = 600.0
TIMEOUT_HINT = (
    "Task is still running on the server; call the corresponding *_get_* tool "
    "with wait=true to continue waiting."
)


async def wait_until(
    fetch: Callable[[], Awaitable[T]],
    is_done: Callable[[T], bool],
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> tuple[T, bool]:
    capped_timeout = max(0.0, min(float(timeout_seconds), MAX_WAIT_SECONDS))
    interval = max(0.01, float(poll_interval))
    deadline = time.monotonic() + capped_timeout

    latest = await fetch()
    while not is_done(latest):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return latest, True
        await asyncio.sleep(min(interval, remaining))
        latest = await fetch()

    return latest, False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/mcp_server/test_waiter.py -v`
Expected: 3 PASSED.

- [ ] **Step 5: Commit**

```bash
git add mcp_server/waiter.py tests/mcp_server/test_waiter.py
git commit -m "feat(mcp): add server-side async waiter with timeout handling"
```

---

### Task 4: Discovery & Article V1/V2 Tools

**Files:**
- Create: `mcp_server/tools/__init__.py`
- Create: `mcp_server/tools/discovery.py`
- Create: `mcp_server/tools/articles.py`
- Test: `tests/mcp_server/test_discovery_and_articles.py`

**Interfaces:**
- Consumes: `StoryAutogenClient`, `McpApiError`, `project_account`, `project_pipeline`, `project_job`, `wait_until`, `TIMEOUT_HINT`
- Produces:
  - `register_discovery_tools(mcp: FastMCP, client: StoryAutogenClient) -> None` (registers `health_check`, `list_pipelines`, `list_accounts`, `list_languages`)
  - `register_article_tools(mcp: FastMCP, client: StoryAutogenClient) -> None` (registers `article_run_url`, `article_run_text`, `article_get_job`, `article_list_jobs`, `article_manage_job`)

- [ ] **Step 1: Write the failing tests for Discovery and Article tools**

Create `tests/mcp_server/test_discovery_and_articles.py`:

```python
import asyncio
import json
from datetime import datetime, timezone

import httpx
from mcp.server.fastmcp import FastMCP

from mcp_server.client import StoryAutogenClient
from mcp_server.config import McpConfig
from mcp_server.tools.articles import register_article_tools
from mcp_server.tools.discovery import register_discovery_tools


def _call_tool(mcp: FastMCP, name: str, args: dict | None = None) -> dict:
    _, structured = asyncio.run(mcp.call_tool(name, args or {}))
    if isinstance(structured, dict) and "result" in structured and len(structured) == 1:
        return structured["result"]
    return structured


def _build_mcp(handler) -> FastMCP:
    cfg = McpConfig(api_url="http://test.local", http_timeout=5.0, wait_timeout=5.0, poll_interval=0.01)
    client = StoryAutogenClient(cfg, transport=httpx.MockTransport(handler))
    mcp = FastMCP("test")
    register_discovery_tools(mcp, client)
    register_article_tools(mcp, client)
    return mcp


def test_discovery_tools():
    now_iso = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/story-studio/status":
            return httpx.Response(200, json={
                "active_index_version": "idx-1",
                "library_sources": 42,
                "worker": {"heartbeat": now_iso},
            })
        if request.url.path == "/pipelines":
            return httpx.Response(200, json=[
                {"id": "p1", "name": "Czech Blog", "type": "article", "language": "Czech", "is_active": True, "step_accounts": {"ai": "a1", "wp": "w1"}},
                {"id": "p2", "name": "Polish Inactive", "type": "article", "language": "Polish", "is_active": False, "step_accounts": {}},
            ])
        if request.url.path == "/accounts":
            return httpx.Response(200, json=[
                {"id": "a1", "name": "DeepSeek", "type": "ai", "config": {"api_key": "secret", "text_model": "deepseek-chat"}},
                {"id": "w1", "name": "CZ WP", "type": "wp", "config": {"site_url": "https://cz.example", "app_password": "pw"}},
            ])
        if request.url.path == "/languages":
            return httpx.Response(200, json=[
                {"code": "cs", "display_name": "Czech", "is_active": True},
                {"code": "xx", "display_name": "Old", "is_active": False},
            ])
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    health = _call_tool(mcp, "health_check")
    assert health["ok"] is True
    assert health["studio_worker_ready"] is True
    assert health["active_index_version"] == "idx-1"

    pipes = _call_tool(mcp, "list_pipelines", {"query": "czech"})
    assert pipes["count"] == 1
    assert pipes["pipelines"][0]["id"] == "p1"

    accs = _call_tool(mcp, "list_accounts", {"account_type": "ai"})
    assert accs["count"] == 1
    assert "secret" not in json.dumps(accs)

    langs = _call_tool(mcp, "list_languages")
    assert langs["count"] == 1
    assert langs["languages"][0]["code"] == "cs"


def test_article_run_url_with_wait_and_manage_job():
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.method == "POST" and request.url.path == "/article-workflows/run":
            return httpx.Response(200, json={"job_id": "j1", "draft_id": "d1", "status": "queued"})
        if request.method == "POST" and request.url.path == "/article-workflows/run-text":
            return httpx.Response(200, json={"job_id": "j2", "draft_id": "d2", "status": "queued"})
        if request.method == "GET" and request.url.path == "/jobs/j1":
            poll_count += 1
            status = "running" if poll_count == 1 else "success"
            return httpx.Response(200, json={
                "id": "j1",
                "status": status,
                "workflow_type": "article_v1",
                "pipeline_id": "p1",
                "pipeline_name": "Czech Blog",
                "progress": 100 if status == "success" else 50,
                "outputs": {"wordpress": {"url": "https://cz.example/post-1"}} if status == "success" else {},
            })
        if request.method == "POST" and request.url.path == "/jobs/j1/cancel":
            return httpx.Response(200, json={"status": "cancelled"})
        if request.method == "POST" and request.url.path == "/article-workflows/j1/retry":
            return httpx.Response(200, json={"job_id": "j3", "draft_id": "d1", "status": "queued"})
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    res = _call_tool(mcp, "article_run_url", {
        "pipeline_id": "p1",
        "source_url": "https://src.example/a",
        "wait": True,
        "timeout_seconds": 5,
    })
    assert res["ok"] is True
    assert res["status"] == "success"
    assert res["published_urls"] == {"wordpress": "https://cz.example/post-1"}
    assert res["timed_out"] is False

    text_res = _call_tool(mcp, "article_run_text", {
        "pipeline_id": "p1",
        "title": "Hello",
        "content": "Body text",
    })
    assert text_res["job_id"] == "j2"

    retry_res = _call_tool(mcp, "article_manage_job", {"job_id": "j1", "action": "retry"})
    assert retry_res["job_id"] == "j3"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/mcp_server/test_discovery_and_articles.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mcp_server.tools'`.

- [ ] **Step 3: Implement `mcp_server/tools/__init__.py`, `discovery.py`, and `articles.py`**

Create `mcp_server/tools/__init__.py`:
```python
"""MCP tool registration modules."""
```

Create `mcp_server/tools/discovery.py`:
```python
from __future__ import annotations

from datetime import datetime
from typing import Any

from mcp.server.fastmcp import FastMCP

from mcp_server.client import McpApiError, StoryAutogenClient
from mcp_server.projections import project_account, project_pipeline


def _is_worker_ready(heartbeat: Any) -> bool:
    if not heartbeat or not isinstance(heartbeat, str):
        return False
    try:
        delta = (datetime.utcnow() - datetime.fromisoformat(heartbeat)).total_seconds()
        return delta < 30
    except ValueError:
        return False


def register_discovery_tools(mcp: FastMCP, client: StoryAutogenClient) -> None:
    @mcp.tool()
    async def health_check() -> dict[str, Any]:
        """Check if local Story Autogen API and Story Studio worker are online."""
        try:
            await client.get("/")
        except McpApiError as exc:
            return {**exc.to_dict(), "api_online": False, "api_url": client.config.api_url}

        studio_worker_ready = False
        active_index_version = None
        library_sources = 0
        try:
            studio = await client.get("/api/story-studio/status")
            if isinstance(studio, dict):
                worker = studio.get("worker") if isinstance(studio.get("worker"), dict) else {}
                studio_worker_ready = _is_worker_ready(worker.get("heartbeat"))
                active_index_version = studio.get("active_index_version")
                library_sources = int(studio.get("library_sources") or 0)
        except McpApiError:
            pass

        return {
            "ok": True,
            "api_online": True,
            "api_url": client.config.api_url,
            "studio_worker_ready": studio_worker_ready,
            "active_index_version": active_index_version,
            "library_sources": library_sources,
        }

    @mcp.tool()
    async def list_pipelines(
        query: str = "",
        language: str = "",
        active_only: bool = True,
    ) -> dict[str, Any]:
        """List configured publishing pipelines (compact summary without prompts)."""
        try:
            rows = await client.get("/pipelines")
        except McpApiError as exc:
            return exc.to_dict()

        q = query.strip().casefold()
        lang = language.strip().casefold()
        projected = []
        for raw in rows or []:
            item = project_pipeline(raw)
            if active_only and not item["is_active"]:
                continue
            if lang and lang not in str(item.get("language") or "").casefold():
                continue
            if q:
                haystack = f"{item.get('id', '')} {item.get('name', '')} {item.get('language', '')}".casefold()
                if q not in haystack:
                    continue
            projected.append(item)

        return {"ok": True, "count": len(projected), "pipelines": projected}

    @mcp.tool()
    async def list_accounts(account_type: str = "") -> dict[str, Any]:
        """List configured accounts with secrets redacted. Filter by ai, wp, fb, or tg."""
        try:
            rows = await client.get("/accounts")
        except McpApiError as exc:
            return exc.to_dict()

        wanted = account_type.strip().casefold()
        projected = []
        for raw in rows or []:
            item = project_account(raw)
            if wanted and str(item.get("type") or "").casefold() != wanted:
                continue
            projected.append(item)

        return {"ok": True, "count": len(projected), "accounts": projected}

    @mcp.tool()
    async def list_languages(active_only: bool = True) -> dict[str, Any]:
        """List configured languages."""
        try:
            rows = await client.get("/languages")
        except McpApiError as exc:
            return exc.to_dict()

        items = [
            {
                "code": r.get("code"),
                "display_name": r.get("display_name"),
                "is_active": bool(r.get("is_active", True)),
            }
            for r in (rows or [])
            if not active_only or bool(r.get("is_active", True))
        ]
        return {"ok": True, "count": len(items), "languages": items}
```

Create `mcp_server/tools/articles.py`:
```python
from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from mcp_server.client import McpApiError, StoryAutogenClient
from mcp_server.projections import project_job
from mcp_server.waiter import TIMEOUT_HINT, wait_until

_TERMINAL_JOB_STATUSES = {"success", "failed", "cancelled"}


async def _wait_for_job(
    client: StoryAutogenClient,
    job_id: str,
    *,
    timeout_seconds: float,
    include_logs: bool = False,
) -> dict[str, Any]:
    raw, timed_out = await wait_until(
        lambda: client.get(f"/jobs/{job_id}"),
        lambda job: str(job.get("status") or "") in _TERMINAL_JOB_STATUSES,
        timeout_seconds=timeout_seconds,
        poll_interval=client.config.poll_interval,
    )
    out = {"ok": True, **project_job(raw, include_logs=include_logs), "timed_out": timed_out}
    if timed_out:
        out["hint"] = TIMEOUT_HINT
    return out


def register_article_tools(mcp: FastMCP, client: StoryAutogenClient) -> None:
    @mcp.tool()
    async def article_run_url(
        pipeline_id: str,
        source_url: str,
        mode: Literal["v1", "v2"] = "v1",
        use_proxy: bool = False,
        use_enrichment: bool = False,
        wait: bool = False,
        timeout_seconds: int = 180,
    ) -> dict[str, Any]:
        """Run V1/V2 article workflow from a source URL. Set wait=true to poll server-side."""
        try:
            created = await client.post_json(
                "/article-workflows/run",
                {
                    "pipeline_id": pipeline_id,
                    "source_url": source_url,
                    "mode": mode,
                    "use_proxy": use_proxy,
                    "use_enrichment": use_enrichment,
                },
            )
            if not wait:
                return {"ok": True, **created}
            return await _wait_for_job(client, created["job_id"], timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_run_text(
        pipeline_id: str,
        title: str,
        content: str,
        mode: Literal["v1", "v2"] = "v1",
        image_url: str = "",
        wait: bool = False,
        timeout_seconds: int = 180,
    ) -> dict[str, Any]:
        """Run V1/V2 article workflow from direct title and plain text content."""
        try:
            created = await client.post_form(
                "/article-workflows/run-text",
                {
                    "pipeline_id": pipeline_id,
                    "mode": mode,
                    "title": title,
                    "content": content,
                    "image_url": image_url,
                },
            )
            if not wait:
                return {"ok": True, **created}
            return await _wait_for_job(client, created["job_id"], timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_get_job(
        job_id: str,
        wait: bool = False,
        timeout_seconds: int = 180,
        include_logs: bool = False,
    ) -> dict[str, Any]:
        """Get compact status and published URLs for an article job."""
        try:
            if wait:
                return await _wait_for_job(
                    client, job_id, timeout_seconds=timeout_seconds, include_logs=include_logs
                )
            raw = await client.get(f"/jobs/{job_id}")
            return {"ok": True, **project_job(raw, include_logs=include_logs)}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_list_jobs(
        status_group: Literal["active", "history"] = "active",
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, Any]:
        """List active or historical article jobs (compact summary)."""
        try:
            capped_size = max(1, min(int(page_size), 25))
            data = await client.get(
                "/jobs",
                params={"status_group": status_group, "page": max(1, int(page)), "page_size": capped_size},
            )
            items = [project_job(item, include_logs=False) for item in (data.get("items") or [])]
            return {
                "ok": True,
                "total": data.get("total", len(items)),
                "page": data.get("page", page),
                "total_pages": data.get("total_pages", 1),
                "jobs": items,
            }
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_manage_job(
        job_id: str,
        action: Literal["cancel", "retry"],
        wait: bool = False,
        timeout_seconds: int = 180,
    ) -> dict[str, Any]:
        """Cancel a running job or retry a failed/cancelled article job."""
        try:
            if action == "cancel":
                res = await client.post_json(f"/jobs/{job_id}/cancel")
                return {"ok": True, "job_id": job_id, "result": res}
            created = await client.post_json(f"/article-workflows/{job_id}/retry")
            if not wait:
                return {"ok": True, **created}
            return await _wait_for_job(client, created["job_id"], timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/mcp_server/test_discovery_and_articles.py -v`
Expected: 2 PASSED.

- [ ] **Step 5: Commit**

```bash
git add mcp_server/tools/__init__.py mcp_server/tools/discovery.py mcp_server/tools/articles.py tests/mcp_server/test_discovery_and_articles.py
git commit -m "feat(mcp): add discovery and article V1/V2 tools"
```

---

### Task 5: Story Studio MCP Tools

**Files:**
- Create: `mcp_server/tools/studio.py`
- Test: `tests/mcp_server/test_studio_tools.py`

**Interfaces:**
- Consumes: `StoryAutogenClient`, `McpApiError`, `project_studio_run_list_item`, `project_studio_run`, `extract_studio_section`, `project_studio_distribution`, `wait_until`, `TIMEOUT_HINT`
- Produces:
  - `register_studio_tools(mcp: FastMCP, client: StoryAutogenClient) -> None` (registers `studio_list_runs`, `studio_start_run`, `studio_get_run`, `studio_read_content`, `studio_update_run`, `studio_distribute`, `studio_get_distribution`, `studio_manage`)

- [ ] **Step 1: Write the failing tests for Story Studio tools**

Create `tests/mcp_server/test_studio_tools.py`:

```python
import asyncio
import json

import httpx
from mcp.server.fastmcp import FastMCP

from mcp_server.client import StoryAutogenClient
from mcp_server.config import McpConfig
from mcp_server.tools.studio import register_studio_tools


def _call_tool(mcp: FastMCP, name: str, args: dict | None = None) -> dict:
    _, structured = asyncio.run(mcp.call_tool(name, args or {}))
    if isinstance(structured, dict) and "result" in structured and len(structured) == 1:
        return structured["result"]
    return structured


def _build_mcp(handler) -> FastMCP:
    cfg = McpConfig(api_url="http://test.local", http_timeout=5.0, wait_timeout=5.0, poll_interval=0.01)
    client = StoryAutogenClient(cfg, transport=httpx.MockTransport(handler))
    mcp = FastMCP("test")
    register_studio_tools(mcp, client)
    return mcp


def test_studio_lifecycle_tools_and_token_compactness():
    seen_request_ids = []
    run_polls = 0
    long_body = " ".join(["narrative"] * 2500)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal run_polls
        if request.method == "POST" and request.url.path == "/api/story-studio/runs":
            body = json.loads(request.content)
            seen_request_ids.append(body["request_id"])
            return httpx.Response(202, json={"id": "r1", "status": "queued", "step": "queued", "draft_version": 0})
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r1":
            run_polls += 1
            status = "running" if run_polls == 1 else "awaiting_review"
            return httpx.Response(200, json={
                "id": "r1",
                "status": status,
                "step": "review",
                "draft_version": 1,
                "usage": {"calls": 2, "input_tokens": 500, "output_tokens": 1200},
                "revisions": [
                    {
                        "version": 1,
                        "content": {
                            "title": "Hidden Truth",
                            "hook": "She opened the door.",
                            "part_1": "She opened the door. Inside waited a letter.",
                            "part_2": long_body,
                            "story": f"She opened the door. Inside waited a letter.\n\n{long_body}",
                        },
                    }
                ],
            })
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/finalize":
            return httpx.Response(200, json={"id": "r1", "status": "finalized", "step": "finalized", "draft_version": 1})
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/distribution":
            return httpx.Response(202, json={
                "run_id": "r1",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Hidden Truth",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1", "content": {"story": long_body}, "progress": {"source_words": 2500, "output_words": 2400}}],
                "deliveries": [{"id": "d1", "translation_id": "tr1", "pipeline_id": "p1", "pipeline_name": "CZ", "language": "Czech", "status": "published", "wp_post_id": 9, "wp_url": "https://cz.example/9"}],
            })
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r1/distribution":
            return httpx.Response(200, json={
                "run_id": "r1",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Hidden Truth",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1", "content": {"story": long_body}, "progress": {"source_words": 2500, "output_words": 2400}}],
                "deliveries": [{"id": "d1", "translation_id": "tr1", "pipeline_id": "p1", "pipeline_name": "CZ", "language": "Czech", "status": "published", "wp_post_id": 9, "wp_url": "https://cz.example/9"}],
            })
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    started = _call_tool(mcp, "studio_start_run", {"brief": "Family secret", "wait": True, "timeout_seconds": 5})
    assert started["ok"] is True
    assert started["status"] == "awaiting_review"
    assert started["hook"] == "She opened the door."
    assert long_body not in json.dumps(started)
    assert seen_request_ids[0].startswith("mcp-")

    sec = _call_tool(mcp, "studio_read_content", {"run_id": "r1", "section": "part1"})
    assert sec["content"] == "She opened the door. Inside waited a letter."

    fin = _call_tool(mcp, "studio_update_run", {"run_id": "r1", "draft_version": 1, "action": "finalize"})
    assert fin["ok"] is True

    dist = _call_tool(mcp, "studio_distribute", {
        "run_id": "r1",
        "draft_version": 1,
        "pipeline_ids": ["p1"],
        "translation_account_id": "a1",
        "wait": True,
        "timeout_seconds": 5,
    })
    assert dist["ok"] is True
    assert dist["deliveries"][0]["post_url"] == "https://cz.example/9"
    assert long_body not in json.dumps(dist)


def test_studio_manage_rejects_invalid_combination():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Should not make HTTP call for invalid action")

    mcp = _build_mcp(handler)
    res = _call_tool(mcp, "studio_manage", {
        "target_type": "run",
        "target_id": "r1",
        "action": "publish",
    })
    assert res["ok"] is False
    assert res["error_code"] == "invalid_action"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/mcp_server/test_studio_tools.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mcp_server.tools.studio'`.

- [ ] **Step 3: Implement `mcp_server/tools/studio.py`**

Create `mcp_server/tools/studio.py`:
```python
from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from mcp_server.client import McpApiError, StoryAutogenClient
from mcp_server.projections import (
    extract_studio_section,
    project_studio_distribution,
    project_studio_run,
    project_studio_run_list_item,
)
from mcp_server.waiter import TIMEOUT_HINT, wait_until

_ACTIVE_RUN_STATUSES = {"queued", "running", "revising", "cancelling"}
_ACTIVE_DIST_STATUSES = {"queued", "running", "waiting_translation", "publishing", "cancelling"}


def _req_id(request_id: str) -> str:
    cleaned = request_id.strip()
    return cleaned if cleaned else f"mcp-{uuid4()}"


def _is_distribution_done(raw: dict[str, Any]) -> bool:
    for tr in raw.get("translations") or []:
        if str(tr.get("status") or "") in _ACTIVE_DIST_STATUSES:
            return False
    for dl in raw.get("deliveries") or []:
        if str(dl.get("status") or "") in _ACTIVE_DIST_STATUSES:
            return False
    return True


async def _wait_for_run(
    client: StoryAutogenClient,
    run_id: str,
    *,
    timeout_seconds: float,
) -> dict[str, Any]:
    raw, timed_out = await wait_until(
        lambda: client.get(f"/api/story-studio/runs/{run_id}"),
        lambda r: str(r.get("status") or "") not in _ACTIVE_RUN_STATUSES,
        timeout_seconds=timeout_seconds,
        poll_interval=client.config.poll_interval,
    )
    out = {"ok": True, **project_studio_run(raw), "timed_out": timed_out}
    if timed_out:
        out["hint"] = TIMEOUT_HINT
    return out


async def _wait_for_distribution(
    client: StoryAutogenClient,
    run_id: str,
    draft_version: int,
    *,
    timeout_seconds: float,
) -> dict[str, Any]:
    raw, timed_out = await wait_until(
        lambda: client.get(
            f"/api/story-studio/runs/{run_id}/distribution",
            params={"draft_version": draft_version},
        ),
        _is_distribution_done,
        timeout_seconds=timeout_seconds,
        poll_interval=client.config.poll_interval,
    )
    out = {"ok": True, **project_studio_distribution(raw), "timed_out": timed_out}
    if timed_out:
        out["hint"] = TIMEOUT_HINT
    return out


def register_studio_tools(mcp: FastMCP, client: StoryAutogenClient) -> None:
    @mcp.tool()
    async def studio_list_runs(page: int = 1) -> dict[str, Any]:
        """List recent Story Studio runs (compact summary)."""
        try:
            rows = await client.get("/api/story-studio/runs", params={"page": max(1, int(page))})
            runs = [project_studio_run_list_item(r) for r in (rows or [])]
            return {"ok": True, "page": max(1, int(page)), "count": len(runs), "runs": runs}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_start_run(
        brief: str,
        target_words: int = 3000,
        wait: bool = False,
        timeout_seconds: int = 240,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Start a new English master Story Studio run. Set wait=true to poll server-side."""
        try:
            created = await client.post_json(
                "/api/story-studio/runs",
                {
                    "brief": brief,
                    "target_words": target_words,
                    "request_id": _req_id(request_id),
                },
            )
            if not wait:
                return {"ok": True, **project_studio_run_list_item(created)}
            return await _wait_for_run(client, created["id"], timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_get_run(
        run_id: str,
        wait: bool = False,
        timeout_seconds: int = 240,
    ) -> dict[str, Any]:
        """Get compact Story Studio run status, hook, and word counts (omits full body)."""
        try:
            if wait:
                return await _wait_for_run(client, run_id, timeout_seconds=timeout_seconds)
            raw = await client.get(f"/api/story-studio/runs/{run_id}")
            return {"ok": True, **project_studio_run(raw)}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_read_content(
        run_id: str,
        section: Literal["hook", "part1", "part2", "full"] = "hook",
        version: int | None = None,
    ) -> dict[str, Any]:
        """Read only the requested story section (hook, part1, part2, or full) from a Studio run."""
        try:
            raw = await client.get(f"/api/story-studio/runs/{run_id}")
            return extract_studio_section(raw, section=section, version=version)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_update_run(
        run_id: str,
        draft_version: int,
        action: Literal["save_hook", "revise", "approve", "finalize"],
        text: str = "",
        wait: bool = False,
        timeout_seconds: int = 240,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Edit hook, request revision, approve, or finalize a Story Studio run."""
        rid = _req_id(request_id)
        try:
            if action == "save_hook":
                res = await client.post_json(
                    f"/api/story-studio/runs/{run_id}/hook",
                    {"draft_version": draft_version, "hook": text, "request_id": rid},
                )
            elif action in ("revise", "approve"):
                res = await client.post_json(
                    f"/api/story-studio/runs/{run_id}/reviews",
                    {"draft_version": draft_version, "decision": action, "note": text, "request_id": rid},
                )
                if action == "revise" and wait:
                    return await _wait_for_run(client, run_id, timeout_seconds=timeout_seconds)
            else:
                res = await client.post_json(
                    f"/api/story-studio/runs/{run_id}/finalize",
                    {"draft_version": draft_version, "request_id": rid},
                )
            return {"ok": True, "run_id": res.get("id", run_id), "status": res.get("status"), "draft_version": res.get("draft_version")}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_distribute(
        run_id: str,
        draft_version: int,
        pipeline_ids: list[str],
        translation_account_id: str,
        action: Literal["translate", "translate_publish"] = "translate_publish",
        wait: bool = False,
        timeout_seconds: int = 240,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Submit a finalized Story Studio version for translation and optional publishing."""
        try:
            raw = await client.post_json(
                f"/api/story-studio/runs/{run_id}/distribution",
                {
                    "draft_version": draft_version,
                    "pipeline_ids": pipeline_ids,
                    "translation_account_id": translation_account_id,
                    "action": action,
                    "request_id": _req_id(request_id),
                },
            )
            if not wait:
                return {"ok": True, **project_studio_distribution(raw)}
            return await _wait_for_distribution(client, run_id, draft_version, timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_get_distribution(
        run_id: str,
        draft_version: int,
        wait: bool = False,
        timeout_seconds: int = 240,
    ) -> dict[str, Any]:
        """Get compact translation and per-site delivery statuses (flags publish_unknown)."""
        try:
            if wait:
                return await _wait_for_distribution(client, run_id, draft_version, timeout_seconds=timeout_seconds)
            raw = await client.get(
                f"/api/story-studio/runs/{run_id}/distribution",
                params={"draft_version": draft_version},
            )
            return {"ok": True, **project_studio_distribution(raw)}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_manage(
        target_type: Literal["run", "distribution", "translation", "delivery"],
        target_id: str,
        action: Literal["cancel", "retry", "publish", "update"],
        draft_version: int | None = None,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Cancel/retry/publish/update Studio runs, distributions, translations, or deliveries."""
        rid = _req_id(request_id)
        routes: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {
            ("run", "retry"): (f"/api/story-studio/runs/{target_id}/retry", {"request_id": rid}),
            ("translation", "cancel"): (f"/api/story-studio/translations/{target_id}/cancel", {"request_id": rid}),
            ("translation", "retry"): (f"/api/story-studio/translations/{target_id}/retry", {"request_id": rid}),
            ("delivery", "cancel"): (f"/api/story-studio/deliveries/{target_id}/cancel", {"request_id": rid}),
            ("delivery", "publish"): (f"/api/story-studio/deliveries/{target_id}/publish", {"request_id": rid}),
            ("delivery", "update"): (f"/api/story-studio/deliveries/{target_id}/update", {"request_id": rid}),
        }
        if target_type == "distribution" and action == "cancel":
            if not draft_version or draft_version <= 0:
                return {
                    "ok": False,
                    "error_code": "bad_request",
                    "message": "draft_version (> 0) is required to cancel a distribution.",
                }
            path = f"/api/story-studio/runs/{target_id}/distribution/cancel"
            payload: dict[str, Any] = {"draft_version": draft_version, "request_id": rid}
        elif (target_type, action) in routes:
            path, payload = routes[(target_type, action)]
        else:
            return {
                "ok": False,
                "error_code": "invalid_action",
                "message": f"Action '{action}' is not supported for target_type '{target_type}'.",
            }

        try:
            res = await client.post_json(path, payload)
            return {"ok": True, "target_type": target_type, "target_id": target_id, "action": action, "result": res}
        except McpApiError as exc:
            return exc.to_dict()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/mcp_server/test_studio_tools.py -v`
Expected: 2 PASSED.

- [ ] **Step 5: Commit**

```bash
git add mcp_server/tools/studio.py tests/mcp_server/test_studio_tools.py
git commit -m "feat(mcp): add Story Studio tools with compact projections"
```

---

### Task 6: FastMCP Server Assembly, Stdio Entrypoint, Smoke Test & Docs

**Files:**
- Create: `mcp_server/server.py`
- Create: `mcp_server/__main__.py`
- Test: `tests/mcp_server/test_server_smoke.py`
- Modify: `README.md` (add concise MCP Server usage section with `mcp_config.json` snippet)

**Interfaces:**
- Consumes: `McpConfig`, `StoryAutogenClient`, `register_discovery_tools`, `register_article_tools`, `register_studio_tools`
- Produces:
  - `create_server(config: McpConfig | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastMCP`
  - `python -m mcp_server` stdio entrypoint

- [ ] **Step 1: Write the failing smoke test**

Create `tests/mcp_server/test_server_smoke.py`:

```python
import asyncio
import json
import subprocess
import sys

from mcp_server.server import create_server


EXPECTED_TOOLS = {
    "health_check",
    "list_pipelines",
    "list_accounts",
    "list_languages",
    "article_run_url",
    "article_run_text",
    "article_get_job",
    "article_list_jobs",
    "article_manage_job",
    "studio_list_runs",
    "studio_start_run",
    "studio_get_run",
    "studio_read_content",
    "studio_update_run",
    "studio_distribute",
    "studio_get_distribution",
    "studio_manage",
}


def test_server_registers_exact_17_tools():
    mcp = create_server()
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == EXPECTED_TOOLS


def test_stdio_entrypoint_speaks_clean_jsonrpc():
    init_req = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "smoke-test", "version": "1.0"},
        },
    })
    initialized_notif = json.dumps({
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
    })
    list_req = json.dumps({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
        "params": {},
    })
    proc = subprocess.run(
        [sys.executable, "-m", "mcp_server"],
        input=f"{init_req}\n{initialized_notif}\n{list_req}\n",
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) >= 2
    parsed = [json.loads(line) for line in lines]
    tools_reply = next(msg for msg in parsed if msg.get("id") == 2)
    tool_names = {t["name"] for t in tools_reply["result"]["tools"]}
    assert tool_names == EXPECTED_TOOLS
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/mcp_server/test_server_smoke.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mcp_server.server'`.

- [ ] **Step 3: Implement `mcp_server/server.py` and `mcp_server/__main__.py`**

Create `mcp_server/server.py`:
```python
from __future__ import annotations

import httpx
from mcp.server.fastmcp import FastMCP

from mcp_server.client import StoryAutogenClient
from mcp_server.config import McpConfig
from mcp_server.tools.articles import register_article_tools
from mcp_server.tools.discovery import register_discovery_tools
from mcp_server.tools.studio import register_studio_tools


def create_server(
    config: McpConfig | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastMCP:
    cfg = config or McpConfig.from_env()
    client = StoryAutogenClient(cfg, transport=transport)
    mcp = FastMCP("story-autogen")
    register_discovery_tools(mcp, client)
    register_article_tools(mcp, client)
    register_studio_tools(mcp, client)
    return mcp
```

Create `mcp_server/__main__.py`:
```python
from __future__ import annotations

from mcp_server.server import create_server


def main() -> None:
    server = create_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run full MCP test suite**

Run: `uv run pytest tests/mcp_server -v`
Expected: all tests PASS (including stdio JSON-RPC smoke test with all 17 tools).

- [ ] **Step 5: Add MCP setup snippet to `README.md`**

Append a concise `## 🔌 Local MCP Server` section to `README.md` showing the `mcp_config.json` snippet (`uv --directory ... run python -m mcp_server`) and the 4 environment variables (`STORY_AUTOGEN_API_URL`, `STORY_AUTOGEN_HTTP_TIMEOUT`, `STORY_AUTOGEN_WAIT_TIMEOUT`, `STORY_AUTOGEN_POLL_INTERVAL`).

- [ ] **Step 6: Commit**

```bash
git add mcp_server/server.py mcp_server/__main__.py tests/mcp_server/test_server_smoke.py README.md
git commit -m "feat(mcp): assemble FastMCP stdio server and add smoke tests"
```
