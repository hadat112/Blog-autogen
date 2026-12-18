# Story Autogen on Cloudflare Workers (TypeScript) — Design Spec

**Date:** 2026-12-18  
**Target:** Separate TypeScript repository (`story-autogen-cf`) deployed on **Cloudflare Workers Free Plan**  
**Scope:** Core platform (`Accounts`, `Pipelines`, `Settings` + `Storage Cleanup`), `Dashboard` (`V1` URL translation & `V2` direct input translation with source article persistence), and `Story Studio` (Vectorize RAG library, English master writing, hook QA & revisions, multi-language WordPress distribution).

---

## 1. Goals & Non-Goals

### Goals
- Run Story Autogen's core workflows on **Cloudflare Workers Free tier** with zero server maintenance and a single `wrangler deploy`.
- Reuse the existing React 19 + Tailwind CSS 4 + TanStack Query UI (`frontend/`) with minimal cleanup.
- Preserve **100% verbatim prompt text** from the existing repository:
  - Copy `studio_worker/prompts/*.md` as raw `.md` files (imported via Wrangler text/raw module rules) without editing wording.
  - Port the exact translation prompt text from `app/domain/translation_prompts.py` verbatim without rewording.
- Persist all extracted/manual source articles in D1 (`articles` with `content_hash`) so the Story Studio vector library is populated organically and protected from cleanup.
- Leverage **Cloudflare Workflows** native step retries and 3-day state durability instead of rebuilding a heavy custom checkpoint/recovery engine.

### Explicit Non-Goals (Cut from Scope)
- **No Facebook publishing** and **no Image Generation** (no `fb` account type, no image model config, no caption-for-FB step).
- **No Telegram notifications** (no `telegram` account type).
- **No Dashboard V3** (URL rewrite). Original writing lives exclusively in **Story Studio**; Dashboard focuses strictly on **V1 (URL translation)** and **V2 (manual input translation)**.
- **No Proxy rotation** in initial release (direct `fetch()` from Cloudflare edge).
- **No Generate Story, Text Story, Model Benchmark, Pattern Library UI, or standalone WP Publisher** screens.
- **No multi-tenant user accounts** (single shared workspace for individual/internal team).

---

## 2. System Architecture & Repo Layout

A single Wrangler project serves both the static React 19 SPA (`Workers Static Assets`) and the Hono TypeScript API (`/api/*`) on the same origin, backed by Cloudflare D1, R2, Vectorize, Workflows, and one SQLite Durable Object.

```mermaid
graph TD
    User[Browser / React 19 SPA] -->|Same-origin HTTPS| Auth[Cloudflare Access / App Token Middleware]
    Auth --> API[Hono Worker API /api/*]
    API <--> D1[(Cloudflare D1 SQLite)]
    API <--> R2[(Cloudflare R2)]
    API --> WF1[ArticleWorkflow - V1/V2]
    API --> WF2[StudioIndexWorkflow]
    API --> WF3[StudioWriteWorkflow]
    API --> WF4[StudioDistributeWorkflow]

    WF1 & WF2 & WF3 & WF4 <--> D1
    WF1 & WF2 & WF3 & WF4 --> DO[AiQuotaGate Durable Object]
    WF1 --> R2
    WF2 & WF3 <--> VEC[(Cloudflare Vectorize 1536d)]

    WF1 & WF2 & WF3 & WF4 --> AI[OpenAI-Compatible AI / Embeddings]
    WF1 & WF4 --> WP[WordPress REST API]
```

### Repository Structure (`story-autogen-cf/`)
```text
story-autogen-cf/
├── wrangler.jsonc                 # Bindings: D1, R2, Vectorize, Workflows, Durable Object, Static Assets
├── package.json
├── drizzle.config.ts
├── prompts/
│   ├── studio/                    # Verbatim copy of studio_worker/prompts/*.md (READ-ONLY)
│   └── translation/               # Verbatim prompts extracted from app/domain/translation_prompts.py (READ-ONLY)
├── src/
│   ├── index.ts                   # Worker entrypoint: Hono app + export Workflows & AiQuotaGate DO
│   ├── env.ts                     # Typed Cloudflare Env bindings
│   ├── middleware/
│   │   └── auth.ts                # Cloudflare Access JWT or APP_ACCESS_TOKEN gate
│   ├── lib/
│   │   ├── crypto.ts              # AES-256-GCM encrypt/decrypt via Web Crypto API
│   │   ├── html-extractor.ts      # Native HTMLRewriter article extractor (low CPU)
│   │   ├── prompts.ts             # Raw prompt loader + variable interpolation (no prompt text edits)
│   │   └── chunker.ts             # Paragraph-safe source text chunking
│   ├── db/
│   │   ├── schema.ts              # Drizzle ORM schema for D1
│   │   └── migrations/            # Generated SQL migrations
│   ├── integrations/
│   │   ├── openai.ts              # OpenAI-compatible chat + embeddings client (DeepSeek thinking-off support)
│   │   └── wordpress.ts           # WordPress REST API (categories, media upload, create/update/verify post)
│   ├── durable-objects/
│   │   └── ai-quota-gate.ts       # Per-(endpoint, api_key) concurrency slot & 429 cooldown coordinator
│   ├── workflows/
│   │   ├── article-workflow.ts    # Dashboard V1 & V2 workflow
│   │   ├── studio-index-workflow.ts
│   │   ├── studio-write-workflow.ts
│   │   └── studio-distribute-workflow.ts
│   ├── services/
│   │   ├── account-service.ts
│   │   ├── pipeline-service.ts
│   │   ├── article-service.ts
│   │   ├── settings-service.ts
│   │   ├── storage-cleanup-service.ts
│   │   └── studio-service.ts
│   └── api/
│       ├── routes/
│       │   ├── accounts.ts
│       │   ├── pipelines.ts
│       │   ├── jobs.ts
│       │   ├── settings.ts
│       │   ├── storage.ts
│       │   └── studio.ts
│       └── app.ts
├── web/                           # React 19 + Tailwind CSS 4 SPA (pruned copy of frontend/)
└── tests/                         # Vitest + @cloudflare/vitest-pool-workers integration tests
```

### Security Model
- **Access Protection:** Every `/api/*` route (except `/api/health`) passes through `auth.ts`:
  - Primary: verifies **Cloudflare Access** (`Cf-Access-Jwt-Assertion` against team JWKS when `CF_ACCESS_TEAM_DOMAIN` & `CF_ACCESS_AUD` are set).
  - Fallback: verifies `APP_ACCESS_TOKEN` (via `Authorization: Bearer` or HttpOnly session cookie set by `/api/auth/login`) for quick deployment before configuring Zero Trust.
- **Credential Encryption at Rest:** `api_key` and WordPress `app_password` are encrypted using **AES-256-GCM** with `APP_ENCRYPTION_KEY` stored as a Cloudflare Secret (`wrangler secret put`). API responses never return plaintext secrets (only masked status).

---

## 3. Data Model (D1, R2, Vectorize)

### Cloudflare D1 (Free: 5 GB, 5M reads/day, 100k writes/day)

#### Configuration Tables
- **`accounts`**:
  - `id` (TEXT PK), `name`, `type` (`'ai' | 'wp'`), `config_encrypted` (TEXT — AES-GCM JSON of secrets), `meta_json` (TEXT — non-secret fields: `base_url`, `text_model`, `embedding_model`, `max_concurrent` [1–8, default 2], `max_source_chars` [1000–50000, nullable], `wp_url`, `wp_username`), `created_at`, `updated_at`.
- **`pipelines`**:
  - `id` (TEXT PK), `name`, `language_code` (FK → `languages.code`), `ai_account_id` (FK → `accounts.id`), `wp_account_id` (FK → `accounts.id`), `wp_category_id` (INTEGER nullable), `wp_status` (`'publish' | 'draft'`, default `'draft'`), `created_at`, `updated_at`.
- **`languages`**:
  - `code` (TEXT PK), `display_name`, `is_active` (INTEGER 0/1), `is_default` (INTEGER 0/1). Seeded with default languages on migration.
- **`app_settings`**:
  - `key` (TEXT PK), `value_json` (TEXT), `updated_at`. Stores `translation_chunk_size` (default `50000`, range `1000–50000`) and `ai_request_timeout` (default `300` seconds).

#### Source Corpus Table (Protected — Feeds Story Studio)
- **`articles`**:
  - `id` (TEXT PK), `source_type` (`'url' | 'manual'`), `url` (TEXT nullable), `canonical_url` (TEXT UNIQUE nullable), `source_domain` (TEXT nullable), `title` (TEXT), `content` (TEXT), `content_hash` (TEXT UNIQUE — SHA-256 of normalized content), `featured_image_url` (TEXT nullable), `language` (TEXT nullable), `word_count` (INTEGER), `created_at`.
  - Automatically upserted by `ArticleWorkflow` on V1 (URL) and V2 (manual input). **Always excluded from Storage Cleanup.**

#### Dashboard Execution Tables
- **`content_drafts`**:
  - `id` (TEXT PK), `article_id` (FK → `articles.id`), `pipeline_id` (FK → `pipelines.id`), `mode` (`'v1_translate' | 'v2_translate'`), `state` (`'queued' | 'generating' | 'publishing' | 'published' | 'publish_unknown' | 'failed' | 'cancelled'`), `source_title`, `source_content`, `translated_title`, `translated_content`, `image_r2_key` (TEXT nullable), `image_url` (TEXT nullable), `chunks_json` (TEXT — array of completed translated chunks for reuse on manual retry), `wp_post_id` (TEXT nullable), `wp_post_url` (TEXT nullable), `error` (TEXT nullable), `created_at`, `updated_at`.
- **`jobs`**:
  - `id` (TEXT PK), `draft_id` (FK → `content_drafts.id` nullable), `pipeline_id` (TEXT nullable), `workflow_instance_id` (TEXT), `workflow_type` (`'article_v1' | 'article_v2'`), `status` (`'queued' | 'running' | 'cancelling' | 'success' | 'failed' | 'cancelled'`), `progress` (INTEGER 0–100), `current_step` (TEXT), `input_summary` (TEXT), `logs_json` (TEXT), `outputs_json` (TEXT), `cancel_requested` (INTEGER 0/1), `started_at`, `finished_at`, `updated_at`.

#### Story Studio Tables
- **`studio_index_state`**:
  - Singleton row (`id = 'default'`): `status` (`'idle' | 'indexing' | 'ready' | 'failed'`), `embedding_account_id`, `embedding_model` (Stali default: `req/text-embedding-3-small`), `embedding_dimensions` (INTEGER, default `1536`), `active_version` (INTEGER), `pending_version` (INTEGER nullable), `indexed_count` (INTEGER), `total_count` (INTEGER), `workflow_instance_id`, `last_error`, `updated_at`.
- **`studio_article_analyses`**:
  - `article_id` (TEXT PK, FK → `articles.id`), `content_hash` (TEXT), `analysis_json` (TEXT — narrative techniques, hooks, pacing), `indexed_version` (INTEGER nullable), `updated_at`.
- **`studio_stories`**:
  - `id` (TEXT PK), `title` (TEXT), `idea_prompt` (TEXT), `target_words` (INTEGER, default `3000`), `writing_account_id` (FK → `accounts.id`), `current_revision_id` (TEXT nullable), `status` (`'generating' | 'ready' | 'failed'`), `workflow_instance_id`, `error`, `created_at`, `updated_at`.
- **`studio_revisions`**:
  - Immutable snapshots: `id` (TEXT PK), `story_id` (FK → `studio_stories.id`), `parent_revision_id` (TEXT nullable), `revision_type` (`'initial' | 'hook_ai' | 'hook_manual'`), `title`, `hook`, `part1_body`, `part2_body`, `full_text`, `word_count`, `usage_json` (input/output/cached tokens), `created_at`.
- **`studio_translations`**:
  - Shared per `(revision_id, language_code)` (UNIQUE): `id` (TEXT PK), `revision_id` (FK → `studio_revisions.id`), `language_code`, `ai_account_id`, `status` (`'queued' | 'running' | 'cancelling' | 'completed' | 'failed' | 'cancelled'`), `chunks_json` (completed translated chunks), `translated_title`, `translated_hook`, `translated_part1`, `translated_part2`, `usage_json`, `timings_json`, `workflow_instance_id`, `cancel_requested` (0/1), `error`, `updated_at`.
- **`studio_deliveries`**:
  - Per WordPress destination: `id` (TEXT PK), `translation_id` (FK → `studio_translations.id`), `pipeline_id` (FK → `pipelines.id`), `wp_account_id`, `wp_category_id`, `wp_status`, `status` (`'queued' | 'publishing' | 'published' | 'publish_unknown' | 'failed' | 'cancelled'`), `wp_post_id`, `wp_post_url`, `remote_modified_gmt`, `error`, `updated_at`.

### Cloudflare R2 (Free: 10 GB, $0 Egress)
- `uploads/{draftId}/{uuid}.{ext}` — Featured images uploaded via Dashboard V2. Cleaned up when their parent draft is deleted via Storage Cleanup.

### Cloudflare Vectorize (Free: 5M Stored Dimensions)
- Single index `story-autogen-vectors` configured at **1536 dimensions** (cosine similarity) — supports up to **~3,250 indexed stories** on Free tier.
- Vector ID: `{article_id}:v{version}`; metadata: `{ article_id, content_hash, index_version }`.
- Queries always filter by `index_version == studio_index_state.active_version`, keeping the active library uninterrupted while a new version is being built.

---

## 4. Workflows, Concurrency & Error Handling

### AI Concurrency & Cooldown (`AiQuotaGate` Durable Object)
- One DO instance per `sha256(base_url + ':' + api_key)`.
- Methods (RPC):
  - `acquire(leaseId, maxConcurrent)`: grants a slot immediately if active leases `< maxConcurrent` and not in cooldown; otherwise returns `{ granted: false, retryAfterMs }` so the calling Workflow can `step.sleep()` without holding CPU. Leases auto-expire after `ai_request_timeout + 30s`.
  - `release(leaseId)`: frees the slot immediately after the AI HTTP call returns.
  - `recordRateLimit(retryAfterSec)`: sets shared cooldown timestamp on HTTP 429.

### Workflow Retry Policy (Native Cloudflare Workflows)
- Every AI or external network step uses native Workflows retries:
  `{ retries: { limit: 3, delay: '10 seconds', backoff: 'exponential' }, timeout: '5 minutes' }`.
- Relies on Workflows' built-in 3-day state durability; no custom multi-version recovery manifest is required.
- WordPress publish steps use `limit: 0` automatic retries on uncertain network timeouts to prevent duplicate posts — timeouts transition directly to `publish_unknown`.

### 1. `ArticleWorkflow` (Dashboard V1 & V2)
1. **`extract-source`** (V1 only): `fetch(url)` → extract title, paragraphs, and optional featured image via native `HTMLRewriter` (stays well under 10ms CPU). Upsert into `articles`. (V2 reads saved title/content from `content_drafts` and upserts `articles`.)
2. **`translate-title`**: Acquire `AiQuotaGate` slot → translate title using verbatim prompt → release slot.
3. **`translate-chunk-{i}`** (loop over chunks sized by account `max_source_chars ?? app_settings.translation_chunk_size`):
   - Check `jobs.cancel_requested` before starting; if set, mark job/draft `cancelled` and exit.
   - Skip if chunk `i` already exists in `content_drafts.chunks_json` (manual retry reuse).
   - Acquire slot → call OpenAI-compatible endpoint with verbatim translation prompt (invariant instructions & source text first for prefix caching) → verify `finish_reason !== 'length'` (explicit truncation throws non-retryable error) → persist chunk in D1 → update job progress.
4. **`publish-wordpress`**:
   - Check `cancel_requested` and skip if `wp_post_id` is already recorded.
   - If `image_r2_key` or `image_url` exists, upload featured image to WordPress media endpoint first.
   - Create WordPress post (`wp_category_id`, `wp_status`).
   - On network timeout / ambiguous 5xx → set draft `state = 'publish_unknown'`, job `status = 'failed'`; user resolves via **Save verified result** (enter existing `wp_post_id`/`wp_post_url` or explicitly confirm not created before retry).

### 2. `StudioIndexWorkflow` (*Prepare Story Library*)
1. Inspect `studio_index_state` + `articles` + `studio_article_analyses`:
   - Ready & matching model/coverage → no-op.
   - Failed pending version with matching model → resume only unembedded `articles`.
   - Changed embedding model/account → bump `pending_version`, preserve existing `studio_article_analyses` where `content_hash` matches, re-embed only vectors.
2. Process in batches of **15 articles per `step.do()`**: generate embeddings (and analysis if missing, using verbatim `index_analysis.md`) → upsert into Vectorize with `index_version = pending_version`.
3. Final step: validate count, swap `active_version = pending_version`, set `status = 'ready'`.

### 3. `StudioWriteWorkflow` (Story Studio Writing & Hook QA)
1. **`retrieve-context`**: Embed `idea_prompt` → query Vectorize (`index_version == active_version`) → load matching techniques from `studio_article_analyses`.
2. **`outline-and-draft`**: Generate English master (~`target_words`, default 3,000) using verbatim `studio_worker/prompts/*.md` (direct DeepSeek calls pass thinking-disabled params). Split into **Part 1** (~1,000 words + hook + cliffhanger) and **Part 2** (resolution); if the model places the Part 1 breakpoint outside tolerance, deterministically snap to the nearest paragraph/sentence boundary without discarding the draft.
3. **`hook-qa`**: Independent AI call seeing **only the hook** (verbatim `hook_review.md` / `hook_rules.md`). If flagged, runs at most 1 repair (`hook_repair.md`) and recheck; title and body remain untouched.
4. **`save-revision`**: Insert immutable `studio_revisions` row and update `studio_stories.current_revision_id`.
- **Hook edits:** Manual hook edits save a new `studio_revisions` row directly via API (zero AI calls). AI composer hook revisions run a single-step workflow (`hook_revise.md` + short factual/transition context) producing a new `studio_revisions` row while preserving `part1_body` and `part2_body`.

### 4. `StudioDistributeWorkflow` (*Finalize & Translate*)
1. Group selected target pipelines by `language_code` → create/reuse 1 `studio_translations` row per language and 1 `studio_deliveries` row per WordPress site.
2. **Per-language translation steps:**
   - If a parent revision already has a completed translation for `language_code` and the current revision is `hook_ai | hook_manual`, reuse translated body/Part 2 and translate **only the changed hook**.
   - Otherwise translate title, hook, and chunked body preserving all paragraphs and the source Part 1 breakpoint (verbatim `translation_system.md`). Record per-step timings and mark reused chunks as `Saved result`.
3. **Per-site WordPress delivery steps** (when mode is `translate_and_publish`):
   - Independent per site; cancelling 1 site preserves the shared language translation if another destination still needs it.
   - **Update previous version:** Checks remote post `modified_gmt` against stored `remote_modified_gmt` before updating; refuses update if unexpected remote edits exist.
   - Ambiguous timeout marks delivery `publish_unknown` and requires explicit post ID reconciliation before any retry.

---

## 5. API Surface & Frontend Reuse

### Hono API Endpoints (`/api/*`)
- **Health & Auth:** `GET /api/health`, `POST /api/auth/login`, `POST /api/auth/logout`
- **Accounts:** `GET/POST /api/accounts`, `GET/PUT/DELETE /api/accounts/:id`, `POST /api/accounts/test`, `POST /api/accounts/ai-models`, `POST /api/accounts/wp-categories`
- **Pipelines:** `GET/POST /api/pipelines`, `GET/PUT/DELETE /api/pipelines/:id`, `GET /api/pipelines/:id/wp-categories`
- **Dashboard & Jobs:**
  - `POST /api/workflows/v1` (start URL translation)
  - `POST /api/workflows/v2` (multipart: title, content, optional image upload to R2 or image URL)
  - `GET /api/jobs` (filters: `status_group`, `workflow_type`, `status`, pagination), `GET /api/jobs/:id`
  - `POST /api/jobs/:id/cancel`, `POST /api/jobs/:id/retry`, `POST /api/jobs/:id/verify-delivery`
- **Settings & Storage:**
  - `GET/PUT /api/settings`, `GET/POST /api/languages`, `PUT /api/languages/:code`
  - `GET /api/storage/stats`, `POST /api/storage/preview-cleanup`, `POST /api/storage/cleanup` (age-based cleanup in days; protects `articles`, `accounts`, `pipelines`, `studio_*`, and active/uncertain/published records; deletes orphaned R2 images)
- **Story Studio:**
  - `GET /api/studio/library`, `POST /api/studio/library/prepare`
  - `GET/POST /api/studio/stories`, `GET /api/studio/stories/:id`, `POST /api/studio/stories/:id/hook` (manual save), `POST /api/studio/stories/:id/revise-hook` (AI revise)
  - `POST /api/studio/stories/:id/distribute`, `GET /api/studio/stories/:id/distributions`
  - `POST /api/studio/distributions/:id/cancel`, `POST /api/studio/deliveries/:id/reconcile`

### Frontend Reuse (`web/`)
- Copy `frontend/` from the existing repo (React 19, Vite, Tailwind CSS 4, TanStack Query, existing UI primitives).
- Prune navigation in `Sidebar.tsx` to **5 screens**: `Dashboard`, `Story Studio`, `Accounts`, `Pipelines`, `Settings`.
- Remove unused pages/components (`GenerateStory`, `TextStory`, `ModelBenchmark`, `PatternLibrary`, `WordPressPublisher`, Facebook/Telegram/Image-gen form fields, V3 toggle, Proxy/Patterns settings tabs).
- Keep all Story Studio UX intact: independent reader + fixed composer, Hook editor, Part 1 / Part 2 / Full story tabs with separate Title/Hook copy actions, Finalize & Translate distribution view with timers, timelines, cancellation, and reconciliation.

---

## 6. Testing & Phased Delivery

### Testing Strategy
- **Worker & Workflow Integration Tests:** Vitest + `@cloudflare/vitest-pool-workers` running against local Miniflare bindings (D1, R2, Vectorize, Workflows, Durable Object) with mocked `fetch()` for OpenAI and WordPress — zero live AI spend or WordPress mutations.
- **Prompt Integrity Test:** Automated test asserting every file in `prompts/studio/` and `prompts/translation/` loads cleanly without missing placeholders.
- **Frontend Verification:** `pnpm exec tsc --noEmit` and `pnpm build`.

### Implementation Phases (for `writing-plans`)
- **Phase 1 — Core + Dashboard:** Wrangler project scaffold, verbatim prompt import setup, Auth + AES-GCM crypto, D1/R2 schema & migrations, `AiQuotaGate` DO, Accounts (AI/WP), Pipelines, Settings & Storage cleanup, `ArticleWorkflow` (V1/V2 + `articles` persistence), and pruned React UI for Dashboard/Accounts/Pipelines/Settings.
- **Phase 2 — Story Studio:** Vectorize binding, `StudioIndexWorkflow`, `StudioWriteWorkflow` (RAG + English master + Hook QA + immutable revisions), `StudioDistributeWorkflow` (multi-language shared translation + per-site WP publishing + cancel/reconcile/update), and Story Studio UI.
