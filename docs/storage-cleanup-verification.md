# Storage settings verification — 2026-12-09

Implemented Settings → Storage & cleanup with count/age/batch preferences, per-category manual cleanup preview and confirmation, optional automatic job/draft count retention, storage breakdown and backup visibility. Defaults: age30 days, newest100 per disposable category, batch100, jobs500, full successful drafts100. Automatic mode is off until explicitly enabled and saved.

Safety properties:

- Retained original input, published final stories, receipts, uncertain/incomplete work and live references are protected. Per the later user instruction, old failed unpublished workflow drafts can now be explicitly abandoned, and eligible failed drafts beyond the configured newest50 can be selected. Counts are soft rather than permission to remove protected work.
- Successful draft compaction stores a checksum-verified, lossless compressed copy in recovery data. App reads return the original content, including after an image upload, without expanding database storage.
- Manual previews expire after10 minutes and are revalidated under a SQLite writer lock. Each cleanup requires a verified full-database backup before mutations. Mutation errors roll back; a preview cannot be reused after success.
- Legacy jobs without a draft retain logs that may contain their sole publication receipt. Source text is never removed. Library dependencies are detected recursively, including unknown/nested settings.
- Combining compaction and intermediate cleanup preserves the final archive regardless of category order.
- Automatic maintenance uses a separate session and skips failures rather than failing a workflow. It only applies the two configured count rules and keeps the configured age and batch guardrails.

Evidence:

- Focused storage/API/retention/readiness checks:53 passed.
- Full Python suite:404 passed,3 skipped,12 failed. The12 failures are the same pre-existing failures independently confirmed against unmodified HEAD and listed in [worker-readiness-verification.md](worker-readiness-verification.md).
- Frontend TypeScript check passed. Production build passed, with Vite's large-chunk advisory.
- Playwright storage-settings flow:2 passed at desktop1440px and mobile390px. Covered default500/100 limits, preference saving, no cleanup on save, required confirmation, invalidation after edits, stale-preview errors and horizontal layout.
- Independent code review identified and drove fixes for sole-source/receipt protection, nested index references, category-order archive loss, refreshed API response hydration and automatic-policy failure isolation. Regression checks exercise these cases against temporary SQLite databases.
- `git diff --check` passed.

No production cleanup was executed. Tests only cleaned temporary databases, and browser cleanup endpoints were stubbed. Native Windows execution was not performed on this Mac. Checkpoint deletion, vector-format conversion and online VACUUM are outside this change.

## UI simplification

The storage subpage now uses concise Vietnamese labels, a two-value usage summary and three primary retention inputs. Category selection, advanced limits and storage/protection details are collapsed initially. The preview lists only nonempty categories. Save, preview invalidation, explicit confirmation and backup requirements are unchanged. Desktop/mobile browser checks cover collapsed defaults, expanded category selection, count configuration, saving, confirmation and stale previews. Frontend typecheck and production build passed. No backend cleanup rules changed in this UI pass.

## Detailed cleanup preview

Manual preview now lists every candidate by record ID, title, date, estimated bytes and operation. It identifies exactly which intermediate copies, chunks, log entries, job records or library vectors will be removed, and which original/final content and receipts remain. Lossless compression is explicitly labelled separately from deletion. Display metadata is included in the locked snapshot digest; title changes invalidate approval. The frontend blocks confirmation if the detailed list is absent or its category counts disagree with the summary. Unique job inputs/outputs are protected even for published drafts unless they exactly duplicate retained draft fields. The final desktop/mobile run passed both tests, including missing-details blocking, category selection, explicit confirmation and stale previews. The full suite remains at12 independently verified pre-existing failures. No production cleanup was run; automatic mode remains disabled on the current installation.

## Age-only manual cleanup

Added a separate action accepting 0–3650 days, default1 day. It bypasses count thresholds for all five supported categories, keeps all safety predicates and a fixed500-operation cap, and stores the mode in the preview for exact locked replay. Saved policy and automatic maintenance are unchanged. The frontend shows the detailed preview next to its originating action and clears approval when the day input changes. Tests cover young completed data below count limits, protected running/failed data and current library, zero days, negative/out-of-range input, the500-operation cap, no implicit deletion on preview, exact execution, and unchanged saved preferences. Focused storage/API/retention32 checks and both desktop/mobile browser flows passed. Full suite:390 passed,3 skipped,12 pre-existing failures. Read-only inspection of the current database found231 eligible operations across77 completed drafts at1 day, and288 operations across96 drafts at0 days; no production cleanup was executed. Independent review found no important issues.

## Failed workflow draft retention (supersedes blanket failure protection)

The user explicitly requested discarding old failed data and retaining at most50 failed articles. Added max_failed_drafts (default50, range0–50), a failed_drafts manual category, and an opt-in include-failed checkbox for age cleanup. Count mode retains the newest configured number of eligible failed workflow drafts and selects older excess without an age wait. Age-only mode applies the chosen age and bypasses count retention. Protected records may exceed the cap. Studio drafts are excluded to preserve their final versions/checkpoints.

Each failed deletion is one atomic bundle: ContentDraft, inactive associated Jobs, WorkflowRecovery, and TextStoryComposition. It protects active/unknown/success jobs, WordPress/media/social receipts, pending deliveries, Studio delivery references and external parent/rerun/recovery ownership. Manual cleanup requires a second explicit API acknowledgement that these failed drafts need not resume; normal confirmation alone is refused. The preview names the draft (including original manual source-title fallback), lists content/input/recovery removal, and describes retained source-library/account/published data. Files/uploads are not unlinked.

Tests use SQLite foreign_keys=ON and exercise oldest2of52 failures, opt-in, explicit acknowledgement, receipt preservation including actual fb_post_id/tg_status fields, linked child jobs/compositions, backup recovery and transaction rollback.46 focused storage/API/retention tests passed; the broader focused set including readiness has53 checks. Both desktop/mobile flows passed with the50 default and mandatory second confirmation. Full suite:403 passed,3 skipped,12 known pre-existing failures. Production inspection was read-only; no production cleanup was executed, and automatic retention remained off. Independent review findings for social receipt fields and manual source titles were fixed.

Existing saved automatic policies are not silently opted into failed-draft deletion: automatic failure cleanup requires a saved max_failed_drafts field from the new preferences. A regression test verifies51 failed drafts remain51 under an old automatic policy, then become50 only after explicitly saving the new quota. No agent-triggered production cleanup was performed.
