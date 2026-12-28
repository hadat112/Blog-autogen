# Story Autogen

[![Python 3.11.x](https://img.shields.io/badge/python-3.11.x-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100.0+-009688.svg)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg)](https://react.dev/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.x-1C3C3C.svg)](https://langchain-ai.github.io/langgraph/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**Story Autogen** is a local-first AI storytelling, translation, rewriting, and multi-platform publishing platform. It combines a FastAPI backend, a React 19 Web UI, local SQLite storage, and a durable LangGraph-powered **Story Studio** worker to manage content production from drafting and review through WordPress, Facebook, and Telegram delivery.

---

## 📋 Table of Contents
- [🚀 Key Features & Workflows](#-key-features--workflows)
- [✨ Story Studio](#-story-studio)
- [🏗 Architecture](#-architecture)
- [📦 Getting Started (Development)](#-getting-started-development)
- [🖱 One-Click Install for Non-Technical Users](#-one-click-install-for-non-technical-users)
- [📦 Packaging Releases](#-packaging-releases)
- [⚙️ Configuration, Concurrency & Storage](#️-configuration-concurrency--storage)
- [🔭 Local Trace Viewer (Optional)](#-local-trace-viewer-optional)
- [🔌 Local MCP Server](#-local-mcp-server)
- [🔧 Troubleshooting](#-troubleshooting)
- [🧪 Development & Testing](#-development--testing)

---

## 🚀 Key Features & Workflows

### 📊 Dashboard (V1 / V2 / V3)
Centralized workspace for launching article jobs and monitoring **Active Tasks** and **Recent Activity** with workflow/status filters, live progress, cancellation, resumable retries, and verified-result reconciliation:
- **V1 (URL Translation):** Fetches source articles from URLs (with optional proxy support and AI enrichment), translates in configurable chunks, and delivers to WordPress, Facebook, and Telegram.
- **V2 (Direct Input):** Accepts a title, plain text content, and an optional image URL or upload directly, then runs either **Translate (V1)** or **Rewrite (V3)** using the selected pipeline. Skips URL fetching, URL-based pattern collection, and source enrichment. Retries resume the saved original input, image, and completed stages.
- **V3 (Article Rewrite):** Reworks a WordPress/URL reference into a localized story with review and publishing controls.

### ✍️ Dedicated Content Workflows
- **Story Studio:** Full RAG-assisted original story creation, hook QA/editing, immutable source revisions, and multi-language translation & distribution (detailed below).
- **Generate Story:** Uses a bounded tool-calling agent to pick stored themes and narrative patterns from the Pattern Library and generate a reviewable draft.
- **Text Story:** 4-step story composition from pasted source text (**Short rewrite** 550–650 words → **Title** → **Image prompt** → **Complete story**), with stage-level retry, cancellation, copyable outputs, and WordPress draft publishing.
- **Model Benchmark:** Sequentially benchmarks 2–5 models from an AI account on a fixed English → Polish story sample to compare latency and reliability, with cancellation and run history.
- **WP Publisher:** Dedicated manual composer (title, content, category, image) for direct WordPress publishing with link-only handoff.
- **Pattern Library:** Stores themes, theme rules, and narrative structures in local SQLite with background collection and analysis.

### 🏢 Multi-Account & Modular Publishing
- **Accounts:** Centralized management for OpenAI-compatible AI providers (with per-account concurrency and source-character overrides), WordPress REST API (Application Passwords), Facebook Pages (Meta Graph API), and Telegram Bots.
- **Pipelines:** Reusable publishing configurations backed by modular, atomic pipeline steps (`prepare_caption`, `publish_wordpress`, `publish_facebook`, `notify_telegram`). A failure in social posting or notifications does not roll back a successful WordPress publication.
- **Safe Handoff:** Published Rewrite/Generate items expose caption and link copy actions; manual WP Publisher exposes link copy only.

---

## ✨ Story Studio

Open **Story Studio** from the sidebar to write original English master stories and distribute them across multiple languages and websites.

### Library Preparation & Indexing
- **Prepare story library** automatically picks the required action: build once, resume a matching failed operation from completed embedding batches, refresh vectors only when the embedding account/model/endpoint changes, or do nothing when the library is already up to date.
- Configure accounts and the embedding model once under **AI settings / Advanced** (selecting Stali defaults to `req/text-embedding-3-small`). Changing the writing account does not rebuild the library.
- Full analysis and synthesis of all stored stories is an explicit Advanced action. Vector refreshes preserve current indexed coverage, and the previous active library remains available until new vectors are validated and activated together.

### Writing, Hook QA & Revisions
- New stories start in **English** with a default target of **3,000 words**; ideas can be entered in any language and no pipeline is needed during drafting. **Writing options** adjusts the next story's target length, and the reader scrolls independently of the fixed chat composer and **Finalize & translate** action.
- Prompts are managed as modular templates under `studio_worker/prompts/`, enforcing first-person hook rules and upfront dramatic openings.
- For new English masters, an independent QA call evaluates only the hook, can repair it once and recheck, and leaves the title and body untouched.
- A separate hook editor supports manual saves without AI calls, and composer requests revise only the hook using short factual/transition context. Both manual and AI edits create immutable source revisions. Older saved stories retain their original language and legacy revision behavior.
- **Part 1** includes the hook, targets ~1,000 words, and stops at a planned cliffhanger; **Part 2** continues to the resolution. If the writer places the breakpoint too early or too late, Studio reuses the saved response and chooses an existing paragraph/sentence breakpoint near the target.
- **Part 1 / Part 2 / Full story** tabs each provide copy actions, alongside dedicated copy buttons for **Title** and **Hook**. Updating the hook updates Part 1 and Full story while preserving the body and Part 2.
- Repetition scoring, fingerprint comparison, and automatic idea rerolls are disabled by default (`NOVELTY_ENABLED = False` in `studio_worker/runner.py`). Initial writing still retrieves narrative techniques and plans an original plot. Direct DeepSeek calls run with thinking disabled to reserve the output budget for story content, and short malformed structured responses may retry once with each attempt recorded.

### Finalize, Translate & Distribution
- **Finalize & translate** saves the current source snapshot and opens a separate distribution view without immediately calling AI or creating posts.
- Select one or more pipelines and a translation AI account, then choose **Translate only** or **Translate & Publish**:
  - Destinations sharing the same language share a single full translation; each website tracks its own pinned account, site URL, category, status, and receipt.
  - Translation preserves all paragraphs and the source Part 1 breakpoint without extra RAG, planning, or QA cycles. Long requests use durable chunks and retries reuse completed responses.
  - A later hook-only source revision can reuse translated bodies and translate only the changed hook.
- **Progress & Telemetry:** Each language and publication job displays source/output word counts, a live elapsed timer, and a durable step timeline (reused chunks are marked **Saved result**). Generation and translation token usage—including cached input and unreported usage—are displayed separately.
- **Cancellation & Recovery:** Supports per-language **Cancel**, per-site **Cancel publication**, and **Cancel all**. Queued work stops immediately; in-flight requests show **Cancelling** until the current network call returns or times out. Cancelling one website preserves a shared language job still needed by another destination. Explicit resume reuses completed chunks and restarts cancelled dependencies.
- **Safe Updates & Reconciliation:** Unknown WordPress outcomes (`publish_unknown`) block duplicate creates until you verify the existing post ID to reconcile the receipt. When a previous destination version exists, **Update previous version** explicitly replaces unposted work or updates the confirmed post while refusing unexpected remote edits or stale destination versions.

---

## 🏗 Architecture

Story Autogen separates the Web UI, API/orchestration layer, durable Studio worker, and external integrations:

- **Web UI (`frontend/`):** React 19, TypeScript, Vite, TanStack Query, and Tailwind CSS 4.
- **API & Services (`app/`):** FastAPI routers (`app/api/routes/`), SQLAlchemy models/migrations (`app/db/`), business services (`app/services/`), `StoryOrchestrator`, and modular pipeline steps (`app/domain/pipeline/steps/`).
- **Durable Studio Worker (`studio_worker/`):** Background LangGraph execution engine with SQLite checkpointing, vector indexing/retrieval, translation distribution, heartbeat readiness checks, and optional OpenTelemetry tracing.
- **Local Storage (`var/`):** SQLite database (`var/story_autogen.db`), LangGraph checkpoints (`var/studio-checkpoints.db`), and verified backups (`var/backups/`).

```mermaid
graph TD
    subgraph "Entry Layer"
        WebUI[React 19 Web UI]
        API[FastAPI Backend]
    end

    subgraph "Core Engine & Workers"
        ORC[StoryOrchestrator & Workflow Runner]
        PL[Pipeline Executor]
        SW[Durable Studio Worker / LangGraph]
        DB[(SQLite DB & Checkpoints)]
    end

    subgraph "Pipeline Steps"
        S1[Prepare Caption]
        S2[WordPress Publish]
        S3[Facebook Publish]
        S4[Telegram Notify]
    end

    subgraph "External Integrations"
        AI[OpenAI-Compatible AI & Embeddings]
        WP[WordPress REST API]
        FB[Meta Graph API]
        TG[Telegram Bot API]
    end

    WebUI <--> API
    API <--> DB
    API --> ORC
    API <--> SW
    SW <--> DB
    SW --> AI
    SW --> WP
    ORC --> PL
    ORC --> AI
    PL --> S1 & S2 & S3 & S4
    S2 --> WP
    S3 --> FB
    S4 --> TG
```

---

## 📦 Getting Started (Development)

### Prerequisites
- **Python:** 3.11.x (`.python-version`)
- **uv:** Python package and environment manager
- **Node.js:** 24 recommended (`.nvmrc`); Vite also supports 20.19+ or 22.12+
- **pnpm:** Frontend package manager
- **API Keys:** An OpenAI-compatible AI endpoint, plus any WordPress, Facebook, or Telegram credentials you plan to use

### Quick Setup

#### macOS / Linux
```bash
uv sync --extra dev
cd frontend && pnpm install
cd ..
./dev.sh
```

#### Windows
```powershell
uv sync --extra dev
cd frontend
pnpm install
cd ..
.\dev.bat
```

Both `dev.sh` and `dev.bat` start three local services together:
- **Backend (FastAPI):** `http://localhost:8000`
- **Durable Studio Worker:** `python -m studio_worker.worker`
- **Frontend (Vite):** `http://localhost:5173`

After starting the app, open **Accounts** in the sidebar to add your AI, WordPress, Facebook, and Telegram accounts, then configure **Pipelines**.

---

## 🖱 One-Click Install for Non-Technical Users

For non-technical users, distribute a packaged release archive instead of asking them to install Node.js or run dev commands. The packaged app serves the prebuilt frontend (`frontend/dist`) directly from FastAPI and starts both the API and the durable Studio worker via `packaging/app_launcher.py`.

### Windows
Send `StoryAutogen-Windows-v<MAJOR.MINOR.PATCH>.zip`:
1. Extract the zip to a new folder.
2. Double-click `install_windows.bat` once (automatically installs a user-local Python 3.11 via pinned Astral `uv` if missing, without altering system Python/PATH).
3. Double-click `run.bat` whenever you want to use the app.
4. Keep the terminal window open and use the dashboard at `http://127.0.0.1:8000`.

*Requirements:* Windows 10/11 with PowerShell 5.1, a browser, and Internet access for first install.

### macOS
Send `StoryAutogen-Mac-v<MAJOR.MINOR.PATCH>.zip`:
1. Install Python 3.11.x if not already installed.
2. Extract the zip to a new folder.
3. Right-click `install_mac.command` → **Open** (first time only).
4. Right-click `run_mac.command` → **Open** to launch.
5. Keep the Terminal window open and use the dashboard at `http://127.0.0.1:8000`.

*Launcher behavior:* The launcher reserves the port, verifies both API and worker heartbeat readiness before opening the browser, stops cleanly on `Ctrl+C`, and creates a timestamped SQLite backup under `var/backups/` before applying any pending schema upgrade.

---

## 📦 Packaging Releases

Build archives on a machine with Python 3.11, `uv`, `pnpm`, and Node 24 (`nvm use`):

```bash
# Build both Windows and macOS archives
python packaging/release_builder.py --platform all

# Or build individually
./packaging/build_windows_release.command
./packaging/build_mac_release.command
```

Outputs are written to `release/StoryAutogen-Windows-v<MAJOR.MINOR.PATCH>.zip` and `release/StoryAutogen-Mac-v<MAJOR.MINOR.PATCH>.zip`.

- Packaging uses the current project version without auto-bumping (`pyproject.toml`, `uv.lock`, and `frontend/package.json` should be updated together for new versions) and never overwrites existing archives.
- Standard archives exclude runtime databases, `config.yaml`, credentials, `.env`, logs, and caches.
- Installers use locked `requirements-release.txt` and verify the full Studio stack (LangGraph, NumPy, OpenTelemetry).
- For explicit private data transfers (including a prepared DB, config, or checkpoints via `packaging/migrate_release_data.py` and `--data-db` / `--config` / `--checkpoint-db`), see [packaging/PACKAGING_GUIDE.md](packaging/PACKAGING_GUIDE.md) and [packaging/TRANSFER_DATA.txt](packaging/TRANSFER_DATA.txt).

---

## ⚙️ Configuration, Concurrency & Storage

Accounts, pipelines, drafts, Studio records, and job history are stored in `var/story_autogen.db`. Global settings are stored in `config.yaml` and managed via **Settings** in the Web UI (**Translation**, **Proxy**, **Patterns**, **Languages**, and **Storage & cleanup**).

### Integration Accounts

| Group | Key Fields | Description |
|-------|------------|-------------|
| **AI Provider** | `api_key`, `base_url`, `text_model`, optional fallback/image/embedding models, concurrency & char limits | Any OpenAI-compatible endpoint for generation, translation, rewriting, and embeddings. |
| **WordPress** | `url`, `username`, `app_password` | Requires a WordPress **Application Password** for REST API access. |
| **Facebook** | `page_id`, `access_token` | Meta Graph API credentials for page posting. |
| **Telegram** | `bot_token`, `chat_id` | Real-time job status notifications. |

### AI Concurrency, Chunking & Recovery
- **Source chunk size:** Defaults to **50,000 source characters** (configurable 1,000–50,000 in **Settings → Translation**). Longer articles are split in order, never truncated. Each AI account can optionally override **Maximum source characters per request** (blank inherits Settings). Fresh runs use the account override; resumed runs keep the chunk layout frozen in their recovery manifest.
- **Per-account concurrency:** Configure **Maximum concurrent AI requests** on each AI account (default `2`, range `1–8`). Pipelines and workflows share the account's request slots; duplicate accounts with the same endpoint and API key share the stricter configured limit. Articles sharing endpoint and credentials use a FIFO queue in the backend, allowing the next article to start once generation is saved while publishing continues.
- **Prefix caching & rate limits:** Translation prompts place invariant instructions and source text before target-language/context fields to support provider prefix caching. HTTP 429 triggers an account cooldown honoring `Retry-After`. Resumable translation/rewrite calls make up to 3 automatic attempts; Rewrite, Pattern Analysis, Generate Story, and Model Benchmark single-attempt calls never silently switch models while still observing cooldowns. Explicit output-token truncation is treated as a failed generation stage.
- **Durable resume & reconciliation:** **Resume** creates a new job linked to the existing draft and reuses saved source fetches, completed chunks, and confirmed publication results across restarts. A changed generation model or prompt version requires a fresh run. If a timeout leaves publication uncertain (`publish_unknown`), verify WordPress first and use **Save verified result** on the Dashboard (entering an existing post ID/URL if published, or permitting retry only after confirming it was not).

### Storage & Cleanup
Manage database usage under **Settings → Storage & cleanup**:
- Displays database, checkpoint, backup, and reusable-space metrics.
- **Count retention:** Configure minimum age, newest records to keep, and maximum records per cleanup (defaults: 500 job history records, 100 full successful non-Studio drafts, 50 failed unpublished workflow drafts). Automatic retention stays **off** until explicitly enabled and saved.
- **Clean by days (*Dung lượng & dọn dẹp → Dọn theo số ngày*):** Enter `0–3650` days and click **Xem dữ liệu sẽ xóa** to preview up to 500 eligible operations without changing saved retention preferences. Failed drafts remain protected unless the separate include-failures option is checked.
- **Safety guarantees:** Every manual or automatic cleanup locks and rechecks eligibility, creates and verifies a full SQLite backup in `var/backups/`, and commits as a single transaction. If a preview is stale or backup fails, nothing is modified. Running, uncertain, published, and referenced work—plus source articles, Studio revisions/translations, accounts, checkpoints, similarity cache, and publication receipts—are protected. Older successful non-Studio draft bodies are compressed with a verified checksum and remain readable in the app. Deleting failed drafts requires an explicit abandonment acknowledgement.

---

## 🔭 Local Trace Viewer (Optional)

To inspect Story Studio OpenTelemetry traces locally with Arize Phoenix:

```bash
# Terminal 1: start Phoenix in its own tool environment
PHOENIX_HOST=127.0.0.1 PHOENIX_PORT=6006 PHOENIX_WORKING_DIR="$PWD/var/phoenix" PHOENIX_ALLOW_EXTERNAL_RESOURCES=false \
  uv tool run --python 3.11 --from arize-phoenix phoenix serve

# Terminal 2: launch Story Autogen with OTLP export enabled
STUDIO_OTLP_ENDPOINT=http://127.0.0.1:6006/v1/traces STUDIO_TRACE_UI_URL=http://127.0.0.1:6006 \
  uv run python packaging/app_launcher.py
```

---

## 🔧 Troubleshooting

1. **WordPress "Unauthorized" Error:** Use a generated **Application Password** (WP Admin → Users → Profile), not your regular WordPress login password.
2. **Facebook Post Failure:** Generate a valid Page Access Token with `pages_manage_posts` and `pages_read_engagement` permissions via Meta's Graph API Explorer.
3. **Frontend Build Fails:** Ensure Node.js is 24 (`.nvmrc`) or Vite-supported 20.19+ / 22.12+.
4. **Windows Cannot Find Python:** Run the latest `install_windows.bat` to auto-install user-local Python 3.11. If downloads are blocked, install Python 3.11 manually with **Add Python to PATH** and rerun the installer.
5. **macOS Blocks `.command` Files:** Right-click the `.command` file, choose **Open**, and confirm the Gatekeeper prompt.
6. **`publish_unknown` Status:** WordPress may have created the post before a timeout. Check WordPress first, then reconcile using **Save verified result** (Dashboard) or the receipt reconciliation control (Story Studio) instead of creating a duplicate.

---

## 🧪 Development & Testing

```bash
# Install dev dependencies
uv sync --extra dev

# Backend tests (no live AI or WordPress calls required)
uv run --extra dev pytest tests -q

# Start backend, durable Studio worker, and frontend together
./dev.sh
```

Frontend checks and mocked Playwright E2E journeys:

```bash
cd frontend
pnpm exec tsc --noEmit
pnpm build

# E2E tests (first run installs Chrome for Playwright)
pnpm test:e2e:install
pnpm test:e2e
# Or run Story Studio suite specifically
pnpm exec playwright test story-studio.spec.ts
```

---

## 🔌 Local MCP Server

Story Autogen exposes a local **stdio** Model Context Protocol server (`python -m mcp_server`) with 17 tools covering discovery, V1/V2 article workflows, and Story Studio runs/distribution. Start the local Story Autogen backend (`./dev.sh`, `uv run uvicorn app.api.main:app`, or the packaged release app) before invoking tools.

Add to your MCP client's `mcp_config.json` (source/dev checkout):

```json
{
  "mcpServers": {
    "story-autogen": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/story-autogen",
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

For an extracted **release build** (no `uv` required), point `command` directly at the release folder's `.venv` Python (`<release-dir>/.venv/bin/python` on Mac or `<release-dir>\.venv\Scripts\python.exe` on Windows) with `"cwd": "<release-dir>"` and `"args": ["-m", "mcp_server"]`:

```json
{
  "mcpServers": {
    "story-autogen": {
      "command": "/path/to/StoryAutogen-Mac-vX.Y.Z/.venv/bin/python",
      "args": ["-m", "mcp_server"],
      "cwd": "/path/to/StoryAutogen-Mac-vX.Y.Z",
      "env": {
        "STORY_AUTOGEN_API_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `STORY_AUTOGEN_API_URL` | `http://127.0.0.1:8000` | Base URL of the local Story Autogen FastAPI server |
| `STORY_AUTOGEN_HTTP_TIMEOUT` | `30.0` | HTTP request timeout in seconds |
| `STORY_AUTOGEN_WAIT_TIMEOUT` | `180.0` | Default server-side polling budget in seconds (`wait=true`) |
| `STORY_AUTOGEN_POLL_INTERVAL` | `3.0` | Polling interval in seconds when `wait=true` |
