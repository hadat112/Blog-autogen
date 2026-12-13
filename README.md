# Blog Autogen

[![Python 3.11.x](https://img.shields.io/badge/python-3.11.x-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100.0+-009688.svg)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg)](https://react.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**Blog Autogen** is an enterprise-grade AI content engine designed to automate the entire lifecycle of digital storytelling. From initial synthesis and image generation to multi-platform publishing and business auditing, it provides a robust "Core-Plugin" pipeline to scale content production with precision.

---

## 📋 Table of Contents
- [🚀 Key Features](#-key-features)
- [🏗 Architecture](#-architecture)
- [🛠 Strategic Analysis](#-strategic-analysis)
- [📦 Getting Started](#-getting-started)
- [🖱 One-Click Install For Non-Technical Users](#-one-click-install-for-non-technical-users)
- [📦 Packaging Releases](#-packaging-releases)
- [⚙️ Configuration](#️-configuration)
- [📖 Usage Guide](#-usage-guide)
- [🔧 Troubleshooting](#-troubleshooting)
- [🗺 Roadmap](#-roadmap)
- [🧪 Development & Testing](#-development--testing)

---

## 🚀 Key Features

### 🤖 AI-Powered Synthesis
- **Dynamic Storytelling:** Generates high-engagement articles and stories based on raw prompts or crawled URLs.
- **Visual Intelligence:** Automated prompt engineering for high-quality image generation (DALL-E/Midjourney style).
- **Social Optimization:** Creates kịch tính (dramatic) captions specifically optimized for Facebook click-through rates.

### 🛠 Modular "Plugin-First" Architecture
- **Flexible Pipeline:** Enable or disable steps (Image Gen, Facebook, WordPress) on the fly.
- **Atomicity:** Each step is independent. A failure in social posting won't roll back a successful WordPress publication.
- **Extensible:** Easily add new publishing integrations (e.g., LinkedIn, Twitter, Medium) by implementing the `BaseStep` interface.

### 🏢 Multi-Account & Multi-Platform
- **WordPress Integration:** Full support for WordPress REST API including media uploads and category management.
- **Facebook Pages:** Automated posting to multiple Facebook pages with custom captioning and image support.
- **Centralized Management:** A modern Web UI to manage multiple accounts, API keys, and job statuses.

### ✍️ Review-First Content Workflows
- **Rewrite Article:** Rework a WordPress reference into a new localized story, then review before publishing.
- **Pattern Library:** Collect themes and narrative structures in local SQLite with independent background analysis.
- **Generate Story:** Let a bounded tool-calling agent choose stored patterns and prepare a reviewable draft.
- **WordPress Publisher:** Compose manual title/content/category/image input and publish to WordPress from one dedicated screen.
- **Dashboard V2:** Select V2 next to V1/V3 to enter content directly. It accepts a title, plain text content and an optional image URL or upload, then runs the same translation/rewrite processing and automatic WordPress/Facebook/Telegram delivery as Dashboard using the selected pipeline. It skips URL fetching, URL-based pattern collection and source enrichment. Retry resumes the saved original input, image and completed stages; request character limits and concurrency remain shared with Dashboard. Jobs use the shared Dashboard Active Tasks and Recent Activity lists with a V2 badge/filter; choose Translate (V1) or Rewrite (V3) inside V2. No new database migration is required for this mode.
- **Safe handoff:** Published Rewrite/Generate items expose caption and link copy actions; manual publishing exposes link only.

### 📊 Alerts
- **Telegram Notifications:** Real-time alerts sent to your Telegram Bot after each job completion.

---

## 🏗 Architecture

The project follows a clean separation of concerns:

- **Entry Layer:** React Web UI backed by FastAPI.
- **Application Services:** Coordinates database models (SQLAlchemy) and execution logic.
- **StoryOrchestrator:** Manages state, thread-safe concurrency, and normalized integration injection.
- **Pipeline Core:** A sequential runner that executes registered plugins (`app/domain/pipeline/steps/`).
- **Adapter Layer:** Isolates external dependencies (AI Models, Social APIs, Storage) from the business logic.

### System Architecture Flow

```mermaid
graph TD
    subgraph "Entry Layer"
        WebUI[React Frontend]
        API[FastAPI Backend]
    end

    subgraph "Core Engine"
        ORC[StoryOrchestrator]
        DB[(SQLite/SQLAlchemy)]
        PL[Pipeline Executor]
    end

    subgraph "Plugins (Steps)"
        P1[AI Content Gen]
        P2[Image Gen]
        P3[WP Publish]
        P4[FB Publish]
        P5[TG Notify]
    end

    subgraph "External Adapters"
        AI[OpenAI-compatible endpoint]
        WP[WordPress REST]
        FB[Meta Graph API]
        TG[Telegram Bot API]
    end

    WebUI <--> API
    API <--> DB
    API --> ORC
    ORC --> PL
    PL --> P1 & P2 & P3 & P4 & P5

    P1 & P2 --> AI
    P3 --> WP
    P4 --> FB
    P5 --> TG
```

---

## 🛠 Strategic Analysis

### 💪 Strengths
- **High Throughput:** Native multithreading support allows processing hundreds of stories simultaneously.
- **Resilience:** Built-in error handling ensures that one failed API call doesn't stop the entire batch.
- **Focused Web Workflow:** Operators manage accounts, pipelines, and job history from one dashboard.
- **Clean Codebase:** Type-hinted Python 3 and a modern React 19 frontend with Tailwind CSS 4.

### ⚠️ Considerations (Weaknesses)
- **Configuration Overhead:** Requires external integrations such as an OpenAI-compatible API endpoint, WordPress, Meta Graph API, and Telegram.
- **Dependency on LLMs:** Quality is highly dependent on the prompt engineering and the stability of the chosen AI provider.
- **Infrastructure:** Requires a stable Python environment and modern Node.js for development builds.

---

## 📦 Getting Started

### Prerequisites
- **Python:** 3.11.x
- **uv:** Python package and environment manager for development
- **Node.js:** 20.19+ or 22.12+ for development/building the Web UI
- **API Keys:** An OpenAI-compatible AI provider, plus any publishing integrations you plan to use.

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

### Configuration
Start the dashboard and add service accounts from the Accounts screen.

---

## 🖱 One-Click Install For Non-Technical Users

For non-technical users, do not ask them to run Node.js or development commands. Build a release zip and send it to them.

### Windows User Flow

Give the user:

```text
StoryAutogen-Windows-v<MAJOR.MINOR.PATCH>.zip
```

They should:

1. Extract the zip.
2. Double-click `install_windows.bat` once. It automatically installs a user-local Python 3.11 runtime if missing.
3. Double-click `run.bat` whenever they want to use the tool.
4. Keep the black terminal window open.
5. Use the dashboard at `http://127.0.0.1:8000`.

Requirements on the user's Windows machine:

- Windows 10 or Windows 11 with PowerShell 5.1.
- Python 3.11 is installed automatically if missing.
- Browser.
- Internet connection for first install.

### macOS User Flow

Give the user:

```text
StoryAutogen-Mac-v<MAJOR.MINOR.PATCH>.zip
```

They should:

1. Extract the zip.
2. Right-click `install_mac.command`, then click `Open`.
3. Right-click `run_mac.command`, then click `Open`.
4. Keep the Terminal window open.
5. Use the dashboard at `http://127.0.0.1:8000`.

Requirements on the user's Mac:

- macOS.
- Python 3.11.x.
- Browser.
- Internet connection for first install.

Full details are in:

```text
packaging/PACKAGING_GUIDE.md
```

---

## 📦 Packaging Releases

The release packages include a prebuilt frontend served by FastAPI from:

```text
frontend/dist
```

The user does not need Node.js. The installer uses locked `requirements-release.txt` and checks the full Studio stack, including LangGraph, NumPy and telemetry. Packaging keeps the project version unchanged, so Windows and Mac can share one version. Use `python packaging/release_builder.py --platform all` to build both. Standard archives exclude runtime data; explicit private transfers can include a prepared DB/config via `--data-db` and `--config`. See `packaging/PACKAGING_GUIDE.md`.

### Build Windows Release

On a build machine with Python 3.11, uv, pnpm and Node 24 (`nvm use`):

```bash
./packaging/build_windows_release.command
```

Output:

```text
release/StoryAutogen-Windows-v<MAJOR.MINOR.PATCH>.zip
```

### Build macOS Release

On a build machine with Python 3.11, uv, pnpm and Node 24 (`nvm use`):

```bash
./packaging/build_mac_release.command
```

Output:

```text
release/StoryAutogen-Mac-v<MAJOR.MINOR.PATCH>.zip
```

The detailed packaging checklist is in:

```text
packaging/PACKAGING_GUIDE.md
```

---

## ⚙️ Configuration Details

The Web UI stores accounts, pipelines, and job history in local SQLite. Global translation settings are stored in `config.yaml`.

**Settings → Storage & cleanup** shows database, checkpoint, backup and reusable-space usage. Configure minimum age, newest records to keep and maximum records per cleanup. The job-history limit defaults to 500 and the full successful-draft limit to 100. Automatic count retention is available but stays off until explicitly enabled and saved. The failed-workflow-draft limit defaults to 50 and can be lowered to 0. Limits are soft: running, uncertain, published and referenced work is protected. Failed unpublished workflow drafts can be explicitly discarded as described below.

For a simple manual action, use **Dung lượng & dọn dẹp → Dọn theo số ngày**. Enter 0–3650 days and select **Xem dữ liệu sẽ xóa**. This mode ignores count-retention thresholds, previews up to 500 eligible operations across all supported categories, and still requires confirmation and a verified backup. Zero days considers all safely completed data; unfinished work and current dependencies remain protected. Failed drafts remain protected unless the separate include-failures checkbox is selected. It does not change saved preferences or automatic retention.

Manual cleanup requires a fresh preview and confirmation. Every manual or automatic cleanup locks and rechecks eligibility, creates a complete SQLite backup in `var/backups/`, verifies it, and commits the cleanup as one transaction. If a preview is stale or the backup fails, nothing is cleaned. Source articles, published stories, Studio revisions/translations, accounts and publication receipts are retained. The optional failed-draft deletion removes the selected failed draft, its original input/content, recovery data, composition and associated inactive jobs; it requires a second explicit abandonment acknowledgement for manual cleanup. Count retention preserves the newest 50 eligible failed workflow drafts by default and proposes excess failures without an age wait; age-only cleanup uses the selected day threshold. Studio drafts, any publication evidence and externally referenced jobs are excluded. Older successful non-Studio draft bodies are compressed with a verified checksum and remain readable through the app; they are not discarded. Checkpoints, story similarity cache and backup files are excluded from deletion. Clearing data frees space inside SQLite for reuse; it does not necessarily shrink the database file. Backups consume additional disk space and are not automatically removed.

Local Web UI database:

```text
var/story_autogen.db
```

Key integration groups include:

| Group | Key Fields | Description |
|-------|------------|-------------|
| **AI Provider** | `api_key`, `base_url`, `text_model`, optional fallback/image models | Any OpenAI-compatible endpoint used for generation and localization. |
| **WordPress** | `url`, `username`, `app_password` | Requires "Application Password" for REST API access. |
| **Facebook** | `page_id`, `access_token` | Meta Graph API credentials for page posting. |
| **Telegram** | `bot_token`, `chat_id` | Used for real-time status notifications. |

---

## 📖 Usage Guide

### Web UI
Use the dashboard to manage accounts, configure legacy pipelines, run prompts/URLs, and monitor every job. Dedicated sidebar screens own Rewrite, Generate Story, Pattern Library, and manual WordPress publishing profiles and drafts.
```bash
# Start both Backend and Frontend in development
./dev.sh
```
- **Backend:** `http://localhost:8000`
- **Frontend:** `http://localhost:5173`

### AI concurrency and recovery

- Each new article translates its chunks in sequence. The AI account sets the maximum concurrent requests shared across pipelines.
- New Rewrite, Pattern Analysis, and Generate Story calls make one attempt and never silently switch models.
- Before a pending schema upgrade, the release launcher creates a timestamped SQLite backup under `var/backups/`; legacy unversioned DB bootstrap also backs up its source.
- A `publish_unknown` draft means WordPress may have created the post after a timeout. Verify WordPress before attempting any manual reconciliation; the app does not automatically retry and risk a duplicate.

### Mode C: Packaged Local Web App
Ideal for non-technical users.

```text
run.bat              Windows
run_mac.command      macOS
```

The packaged dashboard opens at:

```text
http://127.0.0.1:8000
```

---

## 🔧 Troubleshooting

### 1. WordPress "Unauthorized" Error
- **Cause:** Incorrect username or Application Password.
- **Fix:** Ensure you are using a generated **Application Password** (WP Admin > Users > Profile), not your login password.

### 2. Facebook Post Failure
- **Cause:** Expired Page Access Token or insufficient permissions.
- **Fix:** Use the Meta for Developers "Graph API Explorer" to generate a Page Access Token with `pages_manage_posts` and `pages_read_engagement` permissions.

### 3. Frontend Build Fails
- **Cause:** Node.js is too old.
- **Fix:** Use Node 20.19+ or 22.12+. This repo includes `.nvmrc`.

### 4. Windows Cannot Find Python
- **Cause:** Python is missing or was installed without PATH.
- **Fix:** Run the latest `install_windows.bat`; it automatically installs missing Python 3.11. If downloads are blocked, install Python 3.11 manually with **Add Python to PATH**, then rerun the installer.

### 5. macOS Blocks `.command` Files
- **Cause:** Gatekeeper blocks downloaded command files.
- **Fix:** Right-click the command file, click **Open**, then confirm.

---

## 🗺 Roadmap
- [ ] **Multi-Language Support:** Expand beyond English and Vietnamese.
- [ ] **Scheduler Integration:** Native cron-style job scheduling within the Web UI.
- [ ] **Advanced Video Prompts:** Generate prompts for video creation tools (Runway/Luma).
- [ ] **New Adapters:** Support for LinkedIn, Medium, and Ghost CMS.

---

## 🧪 Development & Testing

Contributions are welcome! To set up the development environment:
```bash
uv sync --extra dev
uv run pytest
```

Run the backend and frontend dev servers together:

```bash
./dev.sh
```

Frontend type check:

```bash
cd frontend
./node_modules/.bin/tsc --noEmit
```

Frontend build:

```bash
cd frontend
pnpm build
```

Mocked browser journeys (no production AI or WordPress calls):

```bash
cd frontend
pnpm test:e2e:install  # first run only
pnpm test:e2e
```

---
*Built with precision for the modern content era.*

### Translation recovery and account concurrency

- Translation chunks default to **50,000 source characters**, configurable from 1,000 to 50,000 in Settings. An existing installation is upgraded once; later edits are retained. Longer articles are split in order, never truncated to this character limit.
- Configure **Maximum concurrent AI requests** on each AI account (default 2, range 1–8). Pipelines share that account's request slots. Duplicate accounts using the same endpoint and API key share the stricter configured limit. Different provider keys can still share an organization-level quota, so this setting cannot guarantee avoidance of all rate limits.
- Articles sharing endpoint and credentials use a FIFO queue within the backend process. The next article can start after generation is saved, while publication continues. Other AI workflows share the HTTP request limit.
- Translation prompts place invariant instructions and source text before target-language/context fields to allow provider prefix caching. Cache hits remain provider-dependent; the app does not send additional warm-up requests.
- **Resume** creates a new job linked to the existing draft. Successful source fetching, title/chunk generation, and publication results are retained in the database, including across restarts. A WordPress failure does not require another translation. A changed generation model or prompt version requires a fresh run to avoid mixing outputs; credentials on the original saved account may be repaired.
- The frozen retry manifest retains the original language, chunk layout, sequential/parallel mode, source options, and destination accounts. Historical jobs can only reuse data that still exists.
- If publication might have succeeded before a timeout, verify the destination and use **Save verified result** on the Dashboard before resuming. Enter an existing post ID/URL when delivery succeeded; permit retry only after confirming it did not. Confirmed results are retained even when cancellation arrives during the external request.
- HTTP 429 applies an account cooldown with `Retry-After` support. Resumable translation/rewrite requests make at most three automatic attempts. Existing single-attempt benchmark behavior is preserved and also observes account cooldowns.
- Explicit output-token truncation is a failed generation stage, not a completed translation. Model output limits still apply independently of the source-character setting. No provider API credits or live publishing calls are required by the regression tests.

Each AI account can optionally override **Maximum source characters per request** (1,000–50,000). Leave it blank to inherit Settings. Fresh runs use the account override; resumed runs keep the chunk size already stored in their recovery manifest. This field is independent of account concurrency and requires no additional database migration.

## Story Studio

Use **Story Studio** in the sidebar. **Prepare story library** chooses the work automatically: build once, continue a matching failed operation using completed embedding batches, update only vectors when the embedding account/model/endpoint changes, or do nothing when the current library is ready. Set accounts and the embedding model once under **Advanced**; selecting Stali defaults to `req/text-embedding-3-small`. Changing the writing account does not rebuild the library. Full analysis and synthesis of all stored stories is an explicit Advanced action; updating vectors preserves the current indexed story coverage. The old active library remains available until the new vectors are validated and activated together. The application launcher and development scripts start the durable worker. Python 3.11.x is used throughout the project.

New stories start in **English**, with a default target of 3,000 words. Enter an idea in any language; no pipeline is needed at this stage. **Writing options** changes the next story's length, and **AI settings** controls the writing account and library. The reader scrolls independently of the fixed chat composer and **Finalize & translate** action.

For new English masters, the independent QA call sees only the hook. It can repair the hook once and recheck; title and body remain unchanged. The separate hook editor supports manual saves without AI calls. Composer requests revise only the hook using short factual/transition context. Manual and AI edits create immutable source revisions. Older saved stories retain their original language and legacy revision behavior.

Part 1 includes the hook, aims near 1,000 words and stops at a planned cliffhanger. Part 2 continues to the resolution. **Part 1 / Part 2 / Full story** tabs each offer copy actions, and the title and hook have their own copy buttons. Changing a hook updates the Part 1 caption and full story while preserving the body and Part 2.

**Finalize & translate** saves the current source snapshot and opens a separate distribution view. Select one or more pipelines and a translation AI account, then choose **Translate only** or **Translate & Publish**. Opening the view does not call AI or create posts. Targets with the same language share a full translation; each website has its own pinned account, site URL, category, publication status and receipt. Translation preserves all paragraphs and the source Part 1 breakpoint, with no additional RAG, story planning or QA cycle. Long requests use durable chunks; retry reuses completed responses. A later hook-only source revision can reuse translated bodies and translate only the changed hook.

Each language and publication job shows source/output word counts, a live elapsed timer, and a durable step timeline with start/finish times and durations. Reused chunks are marked **Saved result**. Timing is recorded for new attempts; earlier completed jobs show available word counts without inventing missing timings.

Use per-language **Cancel**, per-site **Cancel publication**, or **Cancel all** for the selected source version. Queued work stops immediately; in-flight work shows **Cancelling** until the current network request returns or times out. No subsequent chunk/retry/publication starts. A sent WordPress request can still succeed, so confirmed receipts are retained and uncertain outcomes require reconciliation. Cancelling one website preserves a shared language job when another destination still needs it. Explicit resume reuses completed chunks and restarts cancelled dependencies.

Generation and translation usage are displayed separately, including cached input and unreported usage. Failed language jobs and failed destinations have separate retries. Unknown WordPress outcomes block another create; verify the existing post ID to reconcile the receipt. When an earlier destination version exists, **Update previous version** explicitly replaces unposted work or updates the confirmed existing post instead of automatically creating another. Updates refuse unexpected remote edits and stale destination versions.

Repetition scoring, fingerprint comparison and automatic idea rerolls remain disabled (`NOVELTY_ENABLED = False` in `studio_worker/runner.py`). Initial writing still retrieves narrative techniques and plans an original plot. Failed generation steps resume their saved artifacts.

If the writer places the first breakpoint too early or too late, Studio reuses the saved response and chooses an existing paragraph/sentence breakpoint near the target instead of discarding the story. Direct DeepSeek calls run with thinking disabled to reserve the output budget for content. Short malformed structured responses may retry once, with each attempt recorded.

For a local trace viewer, start Phoenix in its own tool environment and pass its OTLP endpoint to the application.

```sh
PHOENIX_HOST=127.0.0.1 PHOENIX_PORT=6006 PHOENIX_WORKING_DIR="$PWD/var/phoenix" PHOENIX_ALLOW_EXTERNAL_RESOURCES=false uv tool run --python 3.11 --from arize-phoenix phoenix serve
```

```sh
STUDIO_OTLP_ENDPOINT=http://127.0.0.1:6006/v1/traces STUDIO_TRACE_UI_URL=http://127.0.0.1:6006 uv run python packaging/app_launcher.py
```

Run backend checks with `uv run --extra dev pytest tests -q`. From `frontend`, run `pnpm exec tsc --noEmit`, `pnpm build` and `pnpm exec playwright test story-studio.spec.ts`.

The optional automatic-retention toggle applies three configured rules: old job history, lossless compaction of successful drafts, and excess failed unpublished workflow drafts. Automatic mode stays off until explicitly enabled and saved. Do not enable it if you want to review every individual batch manually. Every batch still requires a verified database backup.
