# Safe storage settings implementation plan

> Execute inline in the user's current source checkout; preserve existing worker readiness edits.

**Goal:** Add explicit, previewed, backed-up cleanup controls without removing final content or resumability.

**Architecture:** A storage service owns validated policies, candidate safety predicates, preview snapshots and SQLite backup transactions. Dedicated routes expose policy/info/preview/execute. A Settings subpage presents protected data and manual controls using existing components.

**Spec:** docs/superpowers/specs/2026-12-09-safe-storage-settings-design.md

## Tasks

- [x] Add failing retention and storage tests covering confirmed success versus unresolved data, count/age/batch limits, referenced indexes, receipt preservation, backup contents/failure, expired/changed preview and transactional consumption.
- [x] Implement app/services/storage_cleanup_service.py and retain legacy hooks using configurable safe job deletion and lossless successful-draft compaction. Use SQLite reserved write lock before revalidation and backup. Refuse non-file-backed SQLite execution. Persist previews with expiry and policy digest; do not treat caller-supplied tokens as approval for newly discovered candidates.
- [x] Add storage routes and register them. Persist policy separately from config.yaml. Reject out-of-range values and unknown categories.
- [x] Add frontend/src/pages/Settings/StorageSettings.tsx plus a typed API module and Settings menu entry. Disable cleanup until preview is current; invalidate preview immediately after edits. Display counts/estimated bytes and explicit inline confirmation. Preserve existing source-collection settings, adding copy distinguishing collection from recovery storage.
- [x] Verify focused tests, full Python suite, frontend typecheck/build, and desktop/mobile browser flow with stubbed cleanup endpoints. Do not execute real cleanup. Record evidence and remaining limitations.

## Review focus

- Missing success receipts and unknown states must fail closed.
- A worker updating between preview and execution must invalidate or exclude changed data.
- Backup failure must leave all content and preview unconsumed.
- Age and keep-newest combine with AND, including deterministic timestamp ties.
- UI must never permit execution of a preview for an edited policy.

## Decisions

- Ruling: the user explicitly requested keeping both legacy count mechanisms. Keep configurable limits (500/100), an explicit automatic toggle off until enabled/saved, lossless compressed draft bodies, and safety predicates/backups for every batch. Original source and sole legacy receipts are protected.
- Vector-format conversion, checkpoint deletion and VACUUM require separate work; they are not necessary for safe retention controls and add avoidable data risk.
