# Story Autogen CF — Clean Code & Architecture Refactor Design Spec

**Date:** 2026-12-18  
**Target:** `story-autogen-cf/` (Cloudflare Workers TypeScript backend + React 19 frontend)  
**Approach:** Bottom-Up Strangler Slices (pure structural refactoring, zero API/DB/behavior changes)

---

## 1. Goals & Strict Non-Regression Constraints

### Goals
- Eliminate the 7 oversized "God Files" (811–1,539 lines) by separating **HTTP routing**, **application services**, **pure domain logic**, and **Cloudflare Workflow orchestration** into focused modules targeting **≤ 350–400 lines per file**.
- Eliminate cross-workflow coupling and copy-pasted boilerplate (`WorkflowStepLike`, retry configs, `AiQuotaGate` slot loop, `textToHtmlParagraphs`, `parseJsonBody`).
- Standardize HTTP JSON request validation across all 5 route modules using `zod` (already installed in `package.json`).
- Eliminate the Vite `> 500 kB` bundle warning via route-level `React.lazy()` code-splitting and remove unused legacy Python types from `web/src/api/types.ts`.

### Strict Safety Constraints (Zero-Regression Rules)
1. **Zero API contract changes:** Every `/api/*` path, HTTP method, status code, request field, and response JSON shape stays 100% identical.
2. **Zero D1 schema changes:** No table/column/migration changes.
3. **Zero prompt changes:** `story-autogen-cf/prompts/studio/*.md` (21 files) and `src/lib/translation-prompts.ts` remain untouched (verified via `diff -rq`).
4. **100% backward-compatible public exports:** Every existing exported class, function, and type keeps its original import path and signature (via clean re-exports where internal modules are extracted).
5. **Unmodified existing test suite:** All **71/71 existing Vitest tests** must pass without altering any existing test assertions after **every** refactor slice.

---

## 2. Target Architecture & Layering

```text
story-autogen-cf/src/
├── api/
│   ├── http.ts                           # [NEW] Shared parseJsonBody + Zod validation helper
│   ├── app.ts
│   └── routes/                           # Thin HTTP handlers (~150–260 lines each)
│       ├── accounts.ts                   # Uses api/http.ts + Zod schemas
│       ├── pipelines.ts                  # Uses api/http.ts + Zod schemas
│       ├── settings.ts                   # Uses api/http.ts + Zod schemas
│       ├── storage.ts                    # Uses api/http.ts + Zod schemas
│       ├── jobs.ts                       # Slimmed (861 -> ~220 lines), delegates to job-service.ts
│       └── studio.ts                     # Slimmed (1,286 -> ~260 lines), delegates to studio-* services
├── services/                             # DB orchestration & business rules
│   ├── account-service.ts
│   ├── pipeline-service.ts
│   ├── article-service.ts
│   ├── settings-service.ts
│   ├── storage-cleanup-service.ts
│   ├── job-service.ts                    # [NEW] V1/V2 intake, R2 upload, list/filter, cancel, retry, verify
│   ├── studio-service.ts                 # Extended with story create/retry/revise-hook orchestration
│   └── studio-distribution-service.ts    # [NEW] Group pipelines, auto_publish/requires_update, retry, cancel, reconcile
├── domain/                               # [NEW] Pure, unit-testable domain logic (no Workflow boilerplate)
│   ├── article-delivery.ts               # Featured image upload (R2/URL), WP create, log/progress helpers
│   ├── studio-indexing.ts                # Action planner, index_analysis validation, batch-8 synthesis mapping
│   ├── studio-writing.ts                 # Outline/3-hook validation, Draft parsing, Hook QA & repair payload builders
│   ├── studio-translation.ts             # English shortcut, SOURCE_SEGMENTS chunking, checked() validation, hook delta
│   └── studio-delivery.ts                # WP create/updatePrevious optimistic lock, ambiguous error mapping, timings
├── workflows/                            # Thin durable Cloudflare Workflows (~200–350 lines each)
│   ├── shared.ts                         # [NEW] WorkflowStepLike, AI_STEP_CONFIG, PUBLISH_STEP_CONFIG, runWithAiQuota, mergeAiUsage
│   ├── article-workflow.ts               # Slimmed (1,067 -> ~320 lines), re-exports textToHtmlParagraphs
│   ├── studio-index-workflow.ts          # Slimmed (1,042 -> ~320 lines), re-exports WorkflowStepLike
│   ├── studio-write-workflow.ts          # Slimmed (1,100 -> ~350 lines)
│   └── studio-distribute-workflow.ts     # Slimmed (1,539 -> ~350 lines)
└── lib/
    ├── html.ts                           # [NEW] textToHtmlParagraphs, stripHtmlTags, decodeHtmlEntities
    ├── html-extractor.ts                 # Slimmed facade (~60 lines) re-exporting 100% of original API
    └── extractors/                       # [NEW]
        ├── url.ts                        # canonicalizeUrl, countWords, normalizeContentForHash, BROWSER_USER_AGENT
        ├── wp-rest.ts                    # Tier 1: /wp-json/wp/v2/posts + ?rest_route fallback
        ├── defuddle.ts                   # Tier 2: defuddle.md fallback
        └── html.ts                       # Tier 3: HTMLRewriter + cleaned DOM fallback
```

---

## 3. Refactor Slices (Bottom-Up Execution Order)

Each slice is independently verified with `tsc --noEmit` + `vitest run` (all 71 tests) before moving on:

1. **Slice 1 — Shared Primitives (`src/lib/html.ts`, `src/workflows/shared.ts`, `src/api/http.ts`):**
   - Extract `textToHtmlParagraphs`, `stripHtmlTags`, `decodeHtmlEntities` into `src/lib/html.ts`.
   - Extract `WorkflowStepLike`, `AI_STEP_CONFIG`, `PUBLISH_STEP_CONFIG`, `runWithAiQuota`, `mergeAiUsage`, `safeJsonParse` into `src/workflows/shared.ts`.
   - Extract `parseJsonBody` with optional Zod schema validation into `src/api/http.ts`.
2. **Slice 2 — Split `src/lib/html-extractor.ts` (811 lines):**
   - Extract `extractors/{url.ts, wp-rest.ts, defuddle.ts, html.ts}` and turn `html-extractor.ts` into a thin facade re-exporting every existing symbol.
3. **Slice 3 — Slim `article-workflow.ts` (1,067 lines):**
   - Switch to `workflows/shared.ts` and `lib/html.ts`; extract delivery/image/progress helpers into `src/domain/article-delivery.ts`. Re-export `textToHtmlParagraphs` & `WorkflowStepLike` from `article-workflow.ts` for backward compatibility.
4. **Slice 4 — Slim `studio-index-workflow.ts` (1,042 lines) & `studio-write-workflow.ts` (1,100 lines):**
   - Switch both to `workflows/shared.ts` (removing cross-workflow imports).
   - Extract pure planning/parsing/validation into `src/domain/studio-indexing.ts` and `src/domain/studio-writing.ts`.
5. **Slice 5 — Slim `studio-distribute-workflow.ts` (1,539 lines):**
   - Switch to `workflows/shared.ts` and `lib/html.ts` (removing cross-workflow import from `article-workflow.ts`).
   - Extract segment chunking/validation/hook-delta into `src/domain/studio-translation.ts` and WP delivery/timing helpers into `src/domain/studio-delivery.ts`.
6. **Slice 6 — Slim `routes/jobs.ts` (861 lines) & `routes/studio.ts` (1,286 lines) + Standardize Zod across all 5 Routes:**
   - Extract `src/services/job-service.ts` and `src/services/studio-distribution-service.ts`, plus story launch helpers in `src/services/studio-service.ts`.
   - Replace all duplicated `parseJsonBody` functions across `accounts.ts`, `pipelines.ts`, `settings.ts`, `storage.ts`, `jobs.ts`, and `studio.ts` with `src/api/http.ts` + Zod schemas.
7. **Slice 7 — Frontend Code-Splitting & Type Cleanup (`story-autogen-cf/web/`):**
   - Convert the 5 page imports in `web/src/App.tsx` to `React.lazy()` wrapped in `<Suspense>`.
   - Prune unused legacy Python types/fields (`fb`, `tg`, `gs`, `v3`, `proxy`, `patterns`, `rewrite`) from `web/src/api/types.ts` with zero UI behavior changes.

---

## 4. Verification Gate (Per Slice & Final)

Every slice must pass all checks before proceeding:
1. `pnpm --dir story-autogen-cf typecheck` → **0 errors**
2. `pnpm --dir story-autogen-cf test` → **7/7 test files, 71/71 existing tests PASS unmodified**
3. `pnpm --dir story-autogen-cf/web exec tsc --noEmit && pnpm --dir story-autogen-cf/web build` → **0 errors** (and no `> 500 kB` chunk warning after Slice 7)
4. `diff -rq -x '__init__.py' -x '__pycache__' studio_worker/prompts story-autogen-cf/prompts/studio` → **0 differences**
5. `XDG_CONFIG_HOME=/tmp/wrangler-xdg WRANGLER_LOG=none pnpm --dir story-autogen-cf exec wrangler deploy --dry-run --outdir /tmp/story-autogen-cf-bundle` → **exit code 0**
