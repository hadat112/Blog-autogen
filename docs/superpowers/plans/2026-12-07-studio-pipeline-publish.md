# Studio pipeline and publish plan

**Goal:** Choose pipeline instead of language and publish the reviewed Studio story through the fixed footer action.

**Spec:** `docs/superpowers/specs/2026-12-07-studio-pipeline-publish-design.md`

- [x] Resolve pipeline language and destination snapshots at run creation, maintaining old API compatibility and retry idempotency.
- [x] Add a Studio publication service reusing WordPressPublishingService, with one durable draft per revision, status CAS, receipt reuse and ambiguous-result handling.
- [x] Expose publication status and a version-checked publish endpoint; preserve human checkpoint synchronization after success.
- [x] Replace language controls with pipeline selection and Approve with Publish; support old stories without a destination and show post receipts.
- [x] Review concurrency, destination pinning, revision freshness, request retries and ambiguous results. Build assets and commit once. No test runs or real publishing per user instructions.

Delivery: frontend type checking and production build completed; Python modules compiled. No tests or external posts were run per user instructions. Independent static review identified mutable publication copies and legacy destination snapshots; corrected with a protected studio draft kind, immutable retry comparisons and persisted destination snapshots. Startup recovery never sends a post.
