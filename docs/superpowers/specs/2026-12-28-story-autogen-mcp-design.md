# Story Autogen Local MCP Server — Design Spec

**Date:** 2026-12-28  
**Scope:** Local Python `story-autogen` backend (`app/` + `studio_worker/`)  
**Transport:** MCP over `stdio` (official Python `mcp` SDK / `FastMCP`)

---

## 1. Problem & Goals

Running translation and publishing directly through an agent skill (`story-wordpress`) forces the host AI agent to ingest full 2,000–4,000 word articles, generate full translations inside the agent's context window, and iterate through multiple shell turns — causing high, unpredictable token consumption.

`story-autogen` already runs all heavy work locally (source fetching, chunked translation using configured AI accounts, WordPress/Facebook/Telegram publishing, and Story Studio RAG drafting + multi-site distribution) behind a FastAPI REST API (`http://127.0.0.1:8000`) and a durable `studio_worker`.

**Goals:**
1. Expose a lean, token-efficient local MCP server (`mcp_server/`) so any MCP-capable agent (Antigravity, Claude Code, Claude Desktop, Cursor) can trigger and monitor **Discovery**, **Article Workflows (V1/V2)**, and **Story Studio** on demand.
2. Keep host-agent token usage minimal and predictable via **Response Projections** (compact metadata summaries by default; full article/story text only on explicit read) and **Server-Side Waiting** (`wait=true` polling inside MCP instead of multi-turn agent polling).
3. Protect credentials strictly: never expose secrets from `Account.config` or raw stack traces to the agent.
4. Keep the MCP server decoupled from core backend internals: zero changes to `app/` or `studio_worker/`; communicate strictly through the running FastAPI HTTP API.

**Non-Goals (YAGNI for v1):**
- No V3 rewrite workflow, Text Story, Generate Story, Pattern Library, or Model Benchmark tools.
- No auto-starting/supervising FastAPI or `studio_worker` from inside the MCP process.
- No Streamable HTTP / remote deployment transport (only `stdio`).
- No account/pipeline write CRUD (creation/editing remains in the Web UI).

---

## 2. Architecture & Module Layout

### 2.1 System Flow

```text
Host Agent (Antigravity / Claude / Cursor)
   │  MCP JSON-RPC over stdio (stdout = protocol only, stderr = logs)
   ▼
mcp_server (FastMCP + httpx.AsyncClient)
   ├─ config.py       (env config & defaults)
   ├─ client.py       (HTTP calls + normalized errors)
   ├─ projections.py  (token-compact views + secret redaction)
   ├─ waiter.py       (server-side polling for wait=true)
   └─ tools/
       ├─ discovery.py
       ├─ articles.py
       └─ studio.py
   │  HTTP JSON / multipart to STORY_AUTOGEN_API_URL (default http://127.0.0.1:8000)
   ▼
Story Autogen FastAPI Backend + SQLite + studio_worker
```

### 2.2 Package & Dependency Changes

- Create `mcp_server/` at the repository root:
  - `mcp_server/__init__.py`
  - `mcp_server/__main__.py` — parses nothing complex, runs `mcp.run(transport="stdio")`
  - `mcp_server/config.py` — `McpConfig` dataclass loaded from environment variables
  - `mcp_server/client.py` — `StoryAutogenClient` async wrapper around `httpx.AsyncClient` and `McpApiError`
  - `mcp_server/projections.py` — pure functions for secret redaction, compact job/run/distribution projections, and section extraction
  - `mcp_server/waiter.py` — generic async polling helper with terminal-state predicate and timeout handling
  - `mcp_server/server.py` — constructs `FastMCP("story-autogen")` and registers all 3 tool modules
  - `mcp_server/tools/__init__.py`
  - `mcp_server/tools/discovery.py`
  - `mcp_server/tools/articles.py`
  - `mcp_server/tools/studio.py`
- Update `pyproject.toml`:
  - Add `"mcp>=1.2.0"` and `"httpx>=0.27.0"` to `[project].dependencies` (remove duplicate `httpx` from `dev` optional dependencies).
  - Add `"mcp_server*"` to `[tool.setuptools.packages.find].include`.

### 2.3 Configuration (Environment Variables)

| Variable | Default | Purpose |
|---|---|---|
| `STORY_AUTOGEN_API_URL` | `http://127.0.0.1:8000` | Base URL of the local FastAPI backend |
| `STORY_AUTOGEN_HTTP_TIMEOUT` | `30` | Per-HTTP-request timeout in seconds |
| `STORY_AUTOGEN_WAIT_TIMEOUT` | `180` | Default max wait duration (seconds) when `wait=true` |
| `STORY_AUTOGEN_POLL_INTERVAL` | `3` | Polling interval (seconds) during server-side wait |

### 2.4 Client Registration Example (`mcp_config.json`)

```json
{
  "mcpServers": {
    "story-autogen": {
      "command": "uv",
      "args": [
        "--directory",
        "/Users/admin/Documents/scripts/story-autogen",
        "run",
        "python",
        "-m",
        "mcp_server"
      ],
      "env": {
        "STORY_AUTOGEN_API_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```

---

## 3. MCP Tool Surface (17 Tools)

All tools return structured JSON-serializable dicts. Tool docstrings and parameter schemas are intentionally concise to minimize system-prompt token overhead.

### 3.1 Discovery Tools (4)

1. **`health_check()`**
   - Calls `GET /` and (best-effort) `GET /api/story-studio/status`.
   - Returns:
     `{ok, api_online, api_url, studio_worker_ready, active_index_version, library_sources}`
   - `studio_worker_ready` is `true` when `worker.heartbeat` is present and within 30 seconds of UTC now (matching `story_studio.py`).

2. **`list_pipelines(query: str = "", language: str = "", active_only: bool = True)`**
   - Calls `GET /pipelines`. Filters in-memory by `active_only`, `language` (case-insensitive substring), and `query` (case-insensitive substring on `id`, `name`, or `language`).
   - Returns `{ok, count, pipelines: [...]}` where each item is projected to:
     `{id, name, type, language, is_active, wp_category_id, channels: {ai: bool, wp: bool, fb: bool, tg: bool}}`.

3. **`list_accounts(account_type: str = "")`**
   - Calls `GET /accounts`. Optional filter by `account_type` (`ai`, `wp`, `fb`, `tg`).
   - Returns `{ok, count, accounts: [...]}` using **strict whitelist projection**:
     - Always: `id`, `name`, `type`
     - If `type == "ai"`: `model` (`config.text_model` or `config.model`), `base_url` (`config.base_url`)
     - If `type == "wp"`: `site_url` (`config.site_url` or `config.url`)
     - If `type == "fb"`: `page_id` (`config.page_id`)
     - If `type == "tg"`: `chat_id` (`config.chat_id`)
   - **Never** includes `api_key`, `password`, `app_password`, `token`, `access_token`, `bot_token`, or raw `config`.

4. **`list_languages(active_only: bool = True)`**
   - Calls `GET /languages`.
   - Returns `{ok, count, languages: [{code, display_name, is_active}]}`.

### 3.2 Article V1 / V2 Tools (5)

5. **`article_run_url(pipeline_id: str, source_url: str, mode: Literal["v1", "v2"] = "v1", use_proxy: bool = False, use_enrichment: bool = False, wait: bool = False, timeout_seconds: int = 180)`**
   - Calls `POST /article-workflows/run`.
   - If `wait=False`: returns `{ok, job_id, draft_id, status}`.
   - If `wait=True`: delegates to `waiter` polling `GET /jobs/{job_id}` until `status in {"success", "failed", "cancelled"}` or timeout, then returns the compact job projection (with `timed_out: bool`).

6. **`article_run_text(pipeline_id: str, title: str, content: str, mode: Literal["v1", "v2"] = "v1", image_url: str = "", wait: bool = False, timeout_seconds: int = 180)`**
   - Calls `POST /article-workflows/run-text` as multipart/form-data (`pipeline_id`, `mode`, `title`, `content`, `image_url`).
   - Supports `wait=True` identically to `article_run_url`.

7. **`article_get_job(job_id: str, wait: bool = False, timeout_seconds: int = 180, include_logs: bool = False)`**
   - Calls `GET /jobs/{job_id}` (or polls via `waiter` when `wait=True`).
   - Compact projection:
     `{ok, job_id, status, workflow_type, pipeline_id, pipeline_name, current_step, progress, draft_id, published_urls, error, timed_out?, recent_logs?}`
   - `published_urls`: extracted from `outputs` (WordPress link/post URL, Facebook URL if present) without dumping full translated text or large output payloads.
   - `recent_logs`: included only when `status == "failed"` or `include_logs=True`, capped to the last 3 entries, each truncated to 240 chars.

8. **`article_list_jobs(status_group: Literal["active", "history"] = "active", page: int = 1, page_size: int = 10)`**
   - Calls `GET /jobs` with `status_group`, `page`, `page_size` (capped at 25).
   - Returns `{ok, total, page, total_pages, jobs: [...]}` using the compact job projection (no logs).

9. **`article_manage_job(job_id: str, action: Literal["cancel", "retry"], wait: bool = False, timeout_seconds: int = 180)`**
   - `action="cancel"` → `POST /jobs/{job_id}/cancel`.
   - `action="retry"` → `POST /article-workflows/{job_id}/retry` (returns new `job_id`, supports `wait=True` on the new `job_id`).

### 3.3 Story Studio Tools (8)

All mutating Story Studio calls accept an optional `request_id: str = ""` and auto-generate `f"mcp-{uuid4()}"` when omitted.

10. **`studio_list_runs(page: int = 1)`**
    - Calls `GET /api/story-studio/runs?page={page}`.
    - Returns compact rows: `{id, status, step, draft_version, brief_preview (<=120 chars), error, created_at}`.

11. **`studio_start_run(brief: str, target_words: int = 3000, wait: bool = False, timeout_seconds: int = 240, request_id: str = "")`**
    - Calls `POST /api/story-studio/runs`.
    - If `wait=True`: polls `GET /api/story-studio/runs/{run_id}` until `status` leaves active processing states (`queued`, `running`, `revising`) or timeout.

12. **`studio_get_run(run_id: str, wait: bool = False, timeout_seconds: int = 240)`**
    - Calls `GET /api/story-studio/runs/{run_id}` (or polls if `wait=True`).
    - Compact projection (**never dumps the full 3,000-word story body**):
      `{ok, run_id, status, step, draft_version, title, hook, word_count, part1_words, part2_words, available_versions, usage_summary, publication, error, timed_out?}`
    - Extracts `title`, `hook`, and word counts from the latest revision in `revisions` (or `payload` fallback).

13. **`studio_read_content(run_id: str, section: Literal["hook", "part1", "part2", "full"] = "hook", version: Optional[int] = None)`**
    - Calls `GET /api/story-studio/runs/{run_id}` and extracts **only** the requested section from the specified revision (defaults to latest `draft_version`).
    - Returns `{ok, run_id, version, section, title, content, word_count}`.

14. **`studio_update_run(run_id: str, draft_version: int, action: Literal["save_hook", "revise", "approve", "finalize"], text: str = "", wait: bool = False, timeout_seconds: int = 240, request_id: str = "")`**
    - Maps `action`:
      - `save_hook` → `POST /api/story-studio/runs/{run_id}/hook` (`{draft_version, hook: text, request_id}`)
      - `revise` → `POST /api/story-studio/runs/{run_id}/reviews` (`{draft_version, decision: "revise", note: text, request_id}`); supports `wait=True` to await the new revision
      - `approve` → `POST /api/story-studio/runs/{run_id}/reviews` (`{draft_version, decision: "approve", note: text, request_id}`)
      - `finalize` → `POST /api/story-studio/runs/{run_id}/finalize` (`{draft_version, request_id}`)

15. **`studio_distribute(run_id: str, draft_version: int, pipeline_ids: list[str], translation_account_id: str, action: Literal["translate", "translate_publish"] = "translate_publish", wait: bool = False, timeout_seconds: int = 240, request_id: str = "")`**
    - Calls `POST /api/story-studio/runs/{run_id}/distribution`.
    - If `wait=True`: polls `GET /api/story-studio/runs/{run_id}/distribution?draft_version={draft_version}` until no translation or delivery is in an active state (`queued`, `running`, `waiting_translation`, `publishing`, `cancelling`) or timeout.

16. **`studio_get_distribution(run_id: str, draft_version: int, wait: bool = False, timeout_seconds: int = 240)`**
    - Calls `GET /api/story-studio/runs/{run_id}/distribution?draft_version={draft_version}` (or polls if `wait=True`).
    - Compact projection:
      - `translations`: `[{id, language, status, source_words, output_words, error}]` (omits full translated body)
      - `deliveries`: `[{id, pipeline_id, pipeline_name, language, status, post_id, post_url, error, needs_reconciliation}]`
      - `needs_reconciliation`: `True` when `status == "publish_unknown"`.

17. **`studio_manage(target_type: Literal["run", "distribution", "translation", "delivery"], target_id: str, action: Literal["cancel", "retry", "publish", "update"], draft_version: Optional[int] = None, request_id: str = "")`**
    - Valid combinations:
      - `("run", "retry")` → `POST /api/story-studio/runs/{target_id}/retry`
      - `("distribution", "cancel")` → `POST /api/story-studio/runs/{target_id}/distribution/cancel` (requires `draft_version`)
      - `("translation", "cancel")` → `POST /api/story-studio/translations/{target_id}/cancel`
      - `("translation", "retry")` → `POST /api/story-studio/translations/{target_id}/retry`
      - `("delivery", "cancel")` → `POST /api/story-studio/deliveries/{target_id}/cancel`
      - `("delivery", "publish")` → `POST /api/story-studio/deliveries/{target_id}/publish`
      - `("delivery", "update")` → `POST /api/story-studio/deliveries/{target_id}/update`
    - Any unsupported combination returns `{ok: False, error_code: "invalid_action", message: ...}` immediately without an HTTP call.

---

## 4. Server-Side Waiter, Error Handling & Safety

### 4.1 Server-Side Waiter (`waiter.py`)
- Polls at `STORY_AUTOGEN_POLL_INTERVAL` (default `3s`) up to `min(timeout_seconds, 600)` seconds.
- On terminal state: returns projected snapshot with `timed_out: False`.
- On timeout: returns the latest projected snapshot with `timed_out: True` and `hint: "Task is still running on the server; call the corresponding *_get_* tool with wait=true to continue waiting."` — **never cancels the server-side job**.

### 4.2 Normalized Errors (`client.py`)
All failures return compact dicts (never raw Python tracebacks):
```json
{
  "ok": false,
  "error_code": "backend_offline | studio_worker_offline | bad_request | not_found | conflict | validation_error | upstream_error | request_error",
  "message": "Human-readable sanitized explanation"
}
```
- `httpx.ConnectError` / `httpx.ConnectTimeout` → `backend_offline` with actionable hint to start `./dev.sh` or the Story Autogen app.
- HTTP `503` on `/api/story-studio/*` → `studio_worker_offline`.
- HTTP `4xx`/`5xx` → parses FastAPI `{code, message, detail}` JSON body when present.

### 4.3 Publishing Safety & Secret Protection
- **No silent duplicate publishes:** `publish_unknown` deliveries are explicitly flagged with `needs_reconciliation: true`; `studio_manage` does not auto-reconcile or re-create them.
- **Secret redaction:** `projections.py` uses strict field whitelisting for accounts and pipelines so API keys, WP passwords, cookies, and bot tokens never enter the agent's context.
- **Stdout hygiene:** `mcp_server` writes zero logs or print output to `stdout`; all diagnostics go strictly to `stderr`.

---

## 5. Testing & Verification Plan

Add `tests/mcp_server/` runnable via `uv run pytest tests/mcp_server`:
1. **`test_projections.py`**
   - Account secret redaction across `ai`, `wp`, `fb`, `tg` accounts.
   - Pipeline projection and `query`/`language`/`active_only` filtering.
   - Article job projection (extracting `published_urls`, truncating/omitting `logs`).
   - Story Studio run projection (confirming 3,000-word body is excluded from `studio_get_run`) and `studio_read_content` section extraction (`hook`, `part1`, `part2`, `full`).
   - Distribution projection (flagging `publish_unknown` with `needs_reconciliation=True`, omitting translated body).
2. **`test_waiter.py`**
   - Resolves immediately when already terminal.
   - Polls until terminal state and returns `timed_out=False`.
   - Stops cleanly at timeout, returns latest snapshot with `timed_out=True`, and does not trigger cancel.
3. **`test_tools.py`**
   - End-to-end tool tests using `httpx.MockTransport` covering all 17 tools, auto-generated `request_id`, invalid `studio_manage` combinations, and normalized error handling (`backend_offline`, `503`, `409`, `404`).
4. **Smoke Verification**
   - Verify `uv run python -m mcp_server` starts cleanly over `stdio`, answers MCP `initialize` + `tools/list` with all 17 tools, and emits zero non-JSON-RPC bytes on `stdout`.
