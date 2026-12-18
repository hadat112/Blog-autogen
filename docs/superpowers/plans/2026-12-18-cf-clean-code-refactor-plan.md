# Story Autogen CF — Clean Code & Architecture Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor `story-autogen-cf/` cleanly from bottom up across 7 vertical slices to eliminate all 7 God Files (811–1,539 lines), remove cross-workflow coupling and duplicated boilerplate, standardize Zod request parsing, and enable Frontend route code-splitting — with **zero behavioral, API, DB schema, or prompt regressions**.

**Architecture:** Strict 4-layer separation (`routes` → `services` → `domain` / `workflows` → `integrations` & `lib`), backed by shared primitives (`src/lib/html.ts`, `src/workflows/shared.ts`, `src/api/http.ts`) and 100% backward-compatible re-exports on every refactored entry file.

**Tech Stack:** TypeScript, Hono, Zod, Drizzle ORM, Cloudflare Workers & Workflows, Vitest, React 19, Vite.

## Global Constraints

- **Zero API contract changes:** All `/api/*` paths, HTTP methods, status codes, request fields, and response JSON shapes must remain 100% unchanged.
- **Zero D1 schema changes:** Do not touch `src/db/schema.ts` or `src/db/migrations/*`.
- **Zero prompt changes:** Do not touch `story-autogen-cf/prompts/studio/*.md` or `src/lib/translation-prompts.ts`.
- **100% backward-compatible exports:** Re-export moved symbols from their original files (`html-extractor.ts`, `article-workflow.ts`, `studio-index-workflow.ts`, etc.).
- **Target file size:** Keep every refactored/new file ≤ 350–400 lines.
- **Zero-regression gate after EVERY task:** `pnpm --dir story-autogen-cf typecheck` (0 errors) and `pnpm --dir story-autogen-cf test` (all **71/71 existing tests** pass unmodified).

---

### Task 1: Shared Primitives (`src/lib/html.ts`, `src/workflows/shared.ts`, `src/api/http.ts`)

**Files:**
- Create: `story-autogen-cf/src/lib/html.ts`
- Create: `story-autogen-cf/src/workflows/shared.ts`
- Create: `story-autogen-cf/src/api/http.ts`

**Interfaces:**
- Produces:
  - `src/lib/html.ts`: `textToHtmlParagraphs(text)`, `stripHtmlTags(html)`, `decodeHtmlEntities(str)`
  - `src/workflows/shared.ts`: `WorkflowStepLike`, `AI_STEP_CONFIG`, `PUBLISH_STEP_CONFIG`, `runWithAiQuota(env, account, step, stepName, fn)`, `mergeAiUsage(a, b)`, `safeJsonParse<T>(raw, fallback)`
  - `src/api/http.ts`: `parseJsonBody<T>(req, schema?: z.ZodType<T>)`

- [ ] **Step 1:** Create `src/lib/html.ts` extracting `textToHtmlParagraphs`, `stripHtmlTags`, and `decodeHtmlEntities` (preserving exact behavior from `article-workflow.ts` and `html-extractor.ts`).
- [ ] **Step 2:** Create `src/workflows/shared.ts` with unified `WorkflowStepLike`, `AI_STEP_CONFIG`, `PUBLISH_STEP_CONFIG`, `runWithAiQuota`, `mergeAiUsage`, and `safeJsonParse`.
- [ ] **Step 3:** Create `src/api/http.ts` with `parseJsonBody(req, schema?)` using `zod` and mapping validation errors cleanly to `badRequest(...)` (`AppError`).
- [ ] **Step 4:** Verify `pnpm --dir story-autogen-cf typecheck && pnpm --dir story-autogen-cf test` (0 errors, 71/71 pass).

---

### Task 2: Split `src/lib/html-extractor.ts` (811 lines → 4 focused modules + facade)

**Files:**
- Create: `story-autogen-cf/src/lib/extractors/url.ts`
- Create: `story-autogen-cf/src/lib/extractors/wp-rest.ts`
- Create: `story-autogen-cf/src/lib/extractors/defuddle.ts`
- Create: `story-autogen-cf/src/lib/extractors/html.ts`
- Modify: `story-autogen-cf/src/lib/html-extractor.ts` (slim facade ~60 lines re-exporting 100% of original symbols)

**Interfaces:**
- Consumes: `src/lib/html.ts`.
- Produces: Identical public API from `src/lib/html-extractor.ts` (`BROWSER_USER_AGENT`, `canonicalizeUrl`, `countWords`, `normalizeContentForHash`, `extractArticleFromHtml`, `fetchAndExtractArticle`, `ExtractionMethod`, `FetchedArticle`).

- [ ] **Step 1:** Extract URL & text normalization helpers into `src/lib/extractors/url.ts`.
- [ ] **Step 2:** Extract Tier 1 WP REST API extractor into `src/lib/extractors/wp-rest.ts`.
- [ ] **Step 3:** Extract Tier 2 Defuddle.md extractor into `src/lib/extractors/defuddle.ts`.
- [ ] **Step 4:** Extract Tier 3 HTMLRewriter + fallback DOM parser into `src/lib/extractors/html.ts`.
- [ ] **Step 5:** Replace `src/lib/html-extractor.ts` with a slim facade orchestrating `fetchAndExtractArticle` and re-exporting all original symbols.
- [ ] **Step 6:** Verify `pnpm --dir story-autogen-cf typecheck && pnpm --dir story-autogen-cf test` (0 errors, 71/71 pass).

---

### Task 3: Slim `src/workflows/article-workflow.ts` (1,067 lines → ~320 lines)

**Files:**
- Create: `story-autogen-cf/src/domain/article-delivery.ts`
- Modify: `story-autogen-cf/src/workflows/article-workflow.ts`

**Interfaces:**
- Consumes: `src/workflows/shared.ts`, `src/lib/html.ts`, `src/lib/html-extractor.ts`.
- Produces: Exact original exports from `src/workflows/article-workflow.ts` (`ArticleWorkflow`, `runArticleWorkflow`, `ArticleWorkflowParams`, `WorkflowStepLike`, `textToHtmlParagraphs`).

- [ ] **Step 1:** Extract job log/progress helpers, R2/URL featured image upload helper, and WordPress publish/ambiguous-error handler into `src/domain/article-delivery.ts`.
- [ ] **Step 2:** Update `src/workflows/article-workflow.ts` to use `workflows/shared.ts`, `lib/html.ts`, and `domain/article-delivery.ts`, keeping re-exports for `WorkflowStepLike` and `textToHtmlParagraphs`.
- [ ] **Step 3:** Verify `pnpm --dir story-autogen-cf typecheck && pnpm --dir story-autogen-cf test` (0 errors, 71/71 pass).

---

### Task 4: Slim `studio-index-workflow.ts` (1,042 lines) & `studio-write-workflow.ts` (1,100 lines)

**Files:**
- Create: `story-autogen-cf/src/domain/studio-indexing.ts`
- Create: `story-autogen-cf/src/domain/studio-writing.ts`
- Modify: `story-autogen-cf/src/workflows/studio-index-workflow.ts`
- Modify: `story-autogen-cf/src/workflows/studio-write-workflow.ts`

**Interfaces:**
- Consumes: `src/workflows/shared.ts`.
- Produces: Exact original exports from both workflow files (`StudioIndexWorkflow`, `runStudioIndexWorkflow`, `StudioIndexWorkflowParams`, `WorkflowStepLike`, `StudioWriteWorkflow`, `runStudioWriteWorkflow`, `StudioWriteWorkflowParams`).

- [ ] **Step 1:** Extract indexing action planner (`noop`/`resume`/`vector_refresh`/`full_index`), strict `index_analysis` parser, and batch-8 `index_synthesis` card mapper into `src/domain/studio-indexing.ts`.
- [ ] **Step 2:** Slim `src/workflows/studio-index-workflow.ts` using `workflows/shared.ts` and `domain/studio-indexing.ts`.
- [ ] **Step 3:** Extract Outline/3-hook parser & validator, Draft parser, Hook QA parser/filter, and `hook_repair`/`hook_revise` payload builders into `src/domain/studio-writing.ts`.
- [ ] **Step 4:** Slim `src/workflows/studio-write-workflow.ts` using `workflows/shared.ts` and `domain/studio-writing.ts` (removing cross-workflow import from `studio-index-workflow.ts`).
- [ ] **Step 5:** Verify `pnpm --dir story-autogen-cf typecheck && pnpm --dir story-autogen-cf test` (0 errors, 71/71 pass).

---

### Task 5: Slim `src/workflows/studio-distribute-workflow.ts` (1,539 lines → ~350 lines)

**Files:**
- Create: `story-autogen-cf/src/domain/studio-translation.ts`
- Create: `story-autogen-cf/src/domain/studio-delivery.ts`
- Modify: `story-autogen-cf/src/workflows/studio-distribute-workflow.ts`

**Interfaces:**
- Consumes: `src/workflows/shared.ts`, `src/lib/html.ts`.
- Produces: Exact original exports from `src/workflows/studio-distribute-workflow.ts` (`StudioDistributeWorkflow`, `runStudioDistributeWorkflow`, `StudioDistributeWorkflowParams`, `DistributeWorkflowStepLike`).

- [ ] **Step 1:** Extract `isEnglishLanguageCode`, `SOURCE_SEGMENTS` builder & chunker, `validateTranslatedSegments`, and hook-only delta payload/continuity builder into `src/domain/studio-translation.ts`.
- [ ] **Step 2:** Extract WordPress create/`updatePrevious` optimistic lock execution, `WpAmbiguousPublishError` state transition, and step timing/usage helpers into `src/domain/studio-delivery.ts`.
- [ ] **Step 3:** Slim `src/workflows/studio-distribute-workflow.ts` using `workflows/shared.ts`, `lib/html.ts`, `domain/studio-translation.ts`, and `domain/studio-delivery.ts` (removing cross-workflow import from `article-workflow.ts`).
- [ ] **Step 4:** Verify `pnpm --dir story-autogen-cf typecheck && pnpm --dir story-autogen-cf test` (0 errors, 71/71 pass).

---

### Task 6: Slim `routes/jobs.ts` (861 lines) & `routes/studio.ts` (1,286 lines) + Standardize Zod across all Routes

**Files:**
- Create: `story-autogen-cf/src/services/job-service.ts`
- Create: `story-autogen-cf/src/services/studio-distribution-service.ts`
- Modify: `story-autogen-cf/src/services/studio-service.ts`
- Modify: `story-autogen-cf/src/api/routes/jobs.ts`
- Modify: `story-autogen-cf/src/api/routes/studio.ts`
- Modify: `story-autogen-cf/src/api/routes/accounts.ts`
- Modify: `story-autogen-cf/src/api/routes/pipelines.ts`
- Modify: `story-autogen-cf/src/api/routes/settings.ts`
- Modify: `story-autogen-cf/src/api/routes/storage.ts`

**Interfaces:**
- Consumes: `src/api/http.ts` (`parseJsonBody` + `zod`).
- Produces: Identical HTTP routes, status codes, and JSON responses on all `/api/*` endpoints.

- [ ] **Step 1:** Extract V1/V2 intake, R2 upload, paginated/filtered job queries, cancel, retry, and `verify-delivery` into `src/services/job-service.ts`; slim `src/api/routes/jobs.ts` to ~220 lines.
- [ ] **Step 2:** Extract story create/retry/revise-hook orchestration into `src/services/studio-service.ts` and distribution grouping/retry/cancel/reconcile/`auto_publish`/`requires_update` enrichment into `src/services/studio-distribution-service.ts`; slim `src/api/routes/studio.ts` to ~260 lines.
- [ ] **Step 3:** Replace local `parseJsonBody` duplicates in `accounts.ts`, `pipelines.ts`, `settings.ts`, `storage.ts`, `jobs.ts`, and `studio.ts` with `src/api/http.ts` + Zod schemas.
- [ ] **Step 4:** Verify `pnpm --dir story-autogen-cf typecheck && pnpm --dir story-autogen-cf test` (0 errors, 71/71 pass).

---

### Task 7: Frontend Route Code-Splitting, Type Cleanup & Final Verification

**Files:**
- Modify: `story-autogen-cf/web/src/App.tsx`
- Modify: `story-autogen-cf/web/src/api/types.ts`

- [ ] **Step 1:** Convert the 5 page imports (`Dashboard`, `StoryStudio`, `Accounts`, `Pipelines`, `Settings`) in `web/src/App.tsx` to `React.lazy()` wrapped in `<Suspense>`.
- [ ] **Step 2:** Prune unused legacy Python types/fields (`fb`, `tg`, `gs`, `v3`, `proxy`, `patterns`, `rewrite`) from `web/src/api/types.ts` without breaking any component.
- [ ] **Step 3:** Run full verification suite:
  - `pnpm --dir story-autogen-cf typecheck` (0 errors)
  - `pnpm --dir story-autogen-cf test` (7/7 files, 71/71 tests PASS)
  - `pnpm --dir story-autogen-cf/web exec tsc --noEmit && pnpm --dir story-autogen-cf/web build` (0 errors, no `> 500 kB` chunk warning)
  - `diff -rq -x '__init__.py' -x '__pycache__' studio_worker/prompts story-autogen-cf/prompts/studio` (0 differences)
  - `XDG_CONFIG_HOME=/tmp/wrangler-xdg WRANGLER_LOG=none pnpm --dir story-autogen-cf exec wrangler deploy --dry-run --outdir /tmp/story-autogen-cf-bundle` (exit code 0)
  - Verify `wc -l` across `story-autogen-cf/src/` confirms all God Files are eliminated.
