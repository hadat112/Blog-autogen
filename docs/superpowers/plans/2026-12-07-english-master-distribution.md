# English master and distribution implementation plan

**Goal:** Write one English source, review only its hook, then select pipelines for shared translations and explicit publication.

**Spec:** `docs/superpowers/specs/2026-12-07-english-master-distribution-design.md`

**Reviewable prototype:** `frontend/public/studio-workflow.html`, served at `/studio-workflow.html` after building the frontend.

**Status:** Production implementation complete; frontend build/typecheck and Python compilation verified. Local server rollout and static review recorded below.

**Global constraints:** Python 3.11, existing SQLite/SQLAlchemy and worker, no new hosted service required, no test-suite runs or paid/live sample work per user instruction. No automatic publication until the user submits the selected source/pipelines in the distribution view.

## Task 1: English master and hook-only editing

**Files:** `app/api/routes/story_studio.py`, `app/services/story_studio_store.py`, `studio_worker/runner.py`, `studio_worker/outputs.py`, `studio_worker/prompts.py`, `frontend/src/api/storyStudio.ts`.

- [x] Default new sources to English and remove the pipeline dependency from creation. Tag new workflow records; preserve existing source languages and publishing history.
- [x] Normalize source components to title, hook, part_1_body and part_2. Derive legacy story/part_1/caption fields for current consumers.
- [x] Change independent QA and automatic repair to hook-only. AI revision receives short factual/transition context and cannot modify title or body.
- [x] Add `POST /api/story-studio/runs/{id}/hook` with `{draft_version, hook, request_id}` for optimistic, immutable manual hook edits without AI calls.
- [x] Add `POST /api/story-studio/runs/{id}/finalize` with `{draft_version, request_id}`; persist the finalized source revision/hash and complete its human checkpoint. Keep existing business `approved` status compatible with a user-facing finalized label.

## Task 2: Durable translation and destination records

**Files:** `app/db/models.py`, `app/db/migrations.py` (migration 14), new `app/services/studio_distribution_store.py`, new `app/api/routes/studio_distribution.py`, `app/api/main.py`.

- [x] Add StudioTranslation and StudioDelivery tables with the snapshots/unique identities defined by the spec. Reuse immutable StudioRevision IDs as source references.
- [x] Add `GET /api/story-studio/runs/{id}/distribution?draft_version=N` for source snapshot, distinct-language jobs, destination jobs and separate usage totals.
- [x] Add `POST /api/story-studio/runs/{id}/distribution` with `{draft_version, pipeline_ids, translation_account_id, action: "translate"|"translate_publish", request_id}`. Validate source finalization and active pipeline/account/category snapshots, deduplicate languages, persist authorization and return queued work without external calls.
- [x] Bind request IDs to the complete normalized submission. Preserve already queued/successful rows on retries and reject stale source versions.

## Task 3: Translation execution and reuse

**Files:** new `studio_worker/translation.py`, new `studio_worker/translation_prompts.py`, `studio_worker/worker.py`, `studio_worker/providers.py`.

- [x] Translate each language directly from the pinned source in one request. Return title, hook and ordered paragraph arrays for Part 1 body/Part 2; never return duplicate full content.
- [x] Pin AI account/model/prompt/locale profile. Put common source reference before target-language instructions, disable reasoning for translation and record actual usage separately.
- [x] Claim work with status CAS and save each response/result durably. Check required components, paragraph coverage/order and source identifiers locally; route suspicious output to needs_review.
- [x] Add `POST /api/story-studio/translations/{id}/retry` for failed-language-only recovery. Reuse matching source-component hashes when only hook/title changes.
- [x] Treat the normal API adapter as the first implementation; keep queue semantics suitable for a later Batch adapter without changing source/delivery identities.

## Task 4: Destination execution and recovery

**Files:** new `app/services/studio_delivery_publishing.py`, `studio_worker/worker.py`, `app/services/story_studio_publishing.py` (reuse gateway), distribution routes.

- [x] Create one protected durable WordPress publication copy per delivery, using its pinned translation and destination. Reuse WordPressPublishingService and conservative unknown-outcome handling.
- [x] Automatically queue publication only when the user selected translate_publish and translation is ready without blocking issues.
- [x] Add explicit publish/retry actions per delivery. Never repeat a create when a receipt exists or the result is unknown; reconcile an existing post through a verified receipt before completing local state.
- [x] Keep source revision, translation profile, destination, authorization and WordPress receipt in audit records. A new source revision cannot silently overwrite existing posts; expose a deliberate update action for that case.

## Task 5: Two-view frontend

**Files:** `frontend/src/pages/StoryStudio/index.tsx`, new `HookEditor.tsx`, new `DistributionView.tsx`, `frontend/src/api/storyStudio.ts`.

- [x] Writing view: English badge, topic/word target, prominent hook editor with manual save and optional AI revision, Part 1/Part 2/Full tabs and copy actions. Remove initial pipeline selection.
- [x] Fixed footer action finalizes the current source and navigates to `/#/story-studio?run=ID&view=distribution&version=N`.
- [x] Distribution view: grouped pipeline checkboxes, translation account, distinct-language/destination counts, translate-only and translate-and-publish actions, per-language preview/usage and per-site publication statuses/receipts/retry.
- [x] Preserve source version when navigating back or refreshing. Warn when a newer source exists, without mutating the pinned jobs. Keep writing and distribution errors separate and retain successful jobs.
- [x] Compile Python, typecheck/build frontend and request independent static review. Honor the no-tests instruction and do not translate/publish a live sample as validation.


## Execution record — 2026-12-08

- Implemented in the existing authorized branch/workspace; user requested autonomous completion and one final commit.
- Ruling: no test suites, paid generations/translations or live publication are run, per the user's explicit instruction. Verification is compilation, frontend build/typecheck, static review, and read-only local health/schema checks.
- Translation and delivery use the existing single durable worker. Full translations are shared by language/profile; long sources are split into durable paragraph chunks to stay within output limits.
- Destination snapshots include the site URL. Account URL changes block delivery rather than silently redirect publication.
- Later revisions require an explicit update action. Earlier unposted deliveries are superseded; confirmed posts are updated by pinned post ID, with a remote-content guard. Newer destination revisions cannot be cancelled by stale update screens.
- Review: independent reviewer reported three initial findings and two follow-up findings; all were addressed. Final static review found no additional Important/Critical issues in the fixes.
- Batch API adapters remain a future extension of the queue, as designed; the running implementation uses regular provider requests.
