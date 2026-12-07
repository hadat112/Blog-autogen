# English master, hook review, translation and publication

## Objective and scope

Redesign Story Studio around one original English master and a separate distribution stage. The user supplies a topic, reviews/refines only the hook, then selects pipelines for full translation and WordPress publication. This document and `frontend/public/studio-workflow.html` are the reviewable design; they do not enable translation or change the running Studio workflow yet. The user has previously authorized autonomous implementation and asked not to run test suites. No paid generation, translation or publication is part of producing this design.

## Interaction

1. **Write English.** Enter a topic and optional word target (default 3,000). No language or pipeline selector. The configured writing AI generates the title, a short hook, Part 1 body and Part 2. Full story and captions are assembled by the backend.
2. **Review hook.** The hook is the primary visible editable field. Saving a manual edit costs no AI tokens. AI-assisted hook revision receives only the existing hook, user note, short factual context and transition into the first body paragraph. It cannot change the title or body. Independent automatic hook QA sees only the hook and English language, with at most one repair/recheck. Existing automatic repetition scoring stays disabled.
3. **Distribute.** The persistent action becomes **Finalize & translate**. It moves to a dedicated distribution view, which pins the English source revision. The user selects target pipelines, translation AI account and either **Translate only** or **Translate & Publish**. Opening this view never starts model or publication work.

The writing view retains the chat composer and independent story scroll. Show a prominent Hook editor, then tabs for **Part 1**, **Part 2**, **Full story**. Each tab has its copy action. Part 1 includes the hook in its Facebook caption, aims near 1,000 words and ends at a planned cliffhanger; Part 2 continues to the actual ending. The full target counts the hook once. The hook is a separate stored component for editing efficiency, not an additional passage outside Part 1.

The distribution view needs more room than a modal: grouped pipeline checkboxes, source version, selected destination count, distinct language count, per-language translation status, per-site publication status, preview/copy actions, retry actions and WordPress receipts. It is a second view within Story Studio, preserving a Back to English source action and the active story URL. AI/library settings can continue to use a modal.

## Single source of truth

Store each immutable source revision as:

```text
title
hook
part_1_body
part_2
language = English
source_revision_id + content_hash + component_hashes
```

Derive `Part 1 = hook + part_1_body`, `caption = Part 1`, and `Full = Part 1 + part_2` with defined paragraph separators. Do not ask the writer or translator to return duplicate full content. Existing saved stories, including non-English stories, remain unchanged and clearly labeled as legacy. The new English default applies to newly created masters.

Source edits use optimistic version checks and always create a new revision. Once distribution is submitted, all jobs pin the selected source revision and hash; they never resolve a mutable “latest story” pointer while running. New source edits cannot silently change queued or published destinations.

## Translation

One translation per distinct target language and model/profile, with multiple destination pipelines referencing it. The current 12 active pipelines represent 11 target languages because Romanian has two destinations; an English master can therefore serve all of them through 11 translations.

Each request receives the English title, hook, Part 1 body and Part 2 once, plus a compact shared glossary/locale profile. It returns each translated component once. Prefer paragraph arrays with stable order/IDs for the bodies, so structural completeness and the source Part 1 boundary can be checked locally. Assemble translated captions/full content by code. Every target language is translated directly from English, never through another target translation.

Use a dedicated translation AI account, defaulting to the configured Studio account. Pipeline AI accounts do not force separate translations for the same language. Model, prompt version and locale profile are part of the cache identity. Put common English source/reference text before target-language instructions for provider prefix caching. Thinking is off for translation. Do not combine all languages into one completion. A batch-capable adapter can later submit separate requests together for delayed processing; the first implementation can use the same durable queue with normal API requests.

Full-content translation does not rerun RAG, plot planning, writing, source QA or cliffhanger selection. The translated Part 1 retains the same narrative breakpoint. Its word count can vary naturally by language; do not force an exact 1,000-word translation by shortening the story.

## Cost and reuse

- Finalize the source before fan-out to avoid multiplying edits across 11 languages.
- Deduplicate target languages while retaining separate WordPress destinations/categories.
- Store each completed translation and receipt; retry only failed languages or destinations.
- For later hook-only source edits, reuse target title/body components if their source hashes and model/profile versions are unchanged. Translate only the new hook with the saved glossary/transition context and rebuild captions/full content locally.
- Treat updates to already published posts as explicit update actions, never another automatic create or silent overwrite.
- Track generation tokens, translation tokens and publishing separately, plus a group total. Use actual provider usage and show unreported usage as unknown, not zero cost.

## Persistence and services

Add a `StudioTranslation` record with source revision/hash, language key, account/model/profile/prompt snapshot, status, translated components, completed artifacts, usage, error and timestamps. Uniqueness is based on source revision/content identity, language and translation configuration.

Add a `StudioDelivery` record per selected source revision and pipeline. It references a translation and pins the destination account/category snapshot, automatic-publication authorization, durable WordPress draft/receipt, status and error. Unique source revision + pipeline prevents duplicate creates from repeated submission. Request IDs bind the exact source version, pipeline selection, account and action.

Keep generation, translation and publishing as separate services. The durable worker claims translation jobs and delivery jobs using conditional status changes, persists responses before validation where recoverable, and never redoes successful steps merely because the worker restarts.

## States and recovery

```text
Master: writing → hook_review → finalized
Translation: queued → translating → ready | needs_review | failed
Delivery: waiting_translation → ready → publishing → published
                                              ↘ failed | unknown
```

`Translate & Publish` explicitly authorizes automatic publication only for the selected source snapshot and pipelines. `Translate only` saves previews without creating posts. Structural omissions or uncertain WordPress receipts block automatic publication for the affected row; successful rows remain available. A delivery retry uses the same durable WordPress draft and pinned destination. Unknown external outcomes require checking/reconciling receipts before any second create request.

## Implementation sequence and verification

1. Introduce English source creation and hook-only revision/manual save, with derived Part 1/full content and legacy compatibility.
2. Add translation/delivery persistence and immutable source/destination snapshots.
3. Add durable translation fan-out, per-language reuse and targeted retries.
4. Add publication fan-out through the existing protected Studio WordPress publishing boundary.
5. Replace the initial pipeline selector with the separate distribution view, previews and grouped status/usage.

Per the user's standing instruction, do not run test suites or paid/live sample work. Compilation, production build and independent static review are the required checks before delivering implementation. Actual translation/publication occurs only when the user submits those actions in the UI.
