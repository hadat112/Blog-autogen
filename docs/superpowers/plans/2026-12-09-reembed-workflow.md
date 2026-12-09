# Separate re-embedding from narrative-library rebuilding

User authorizes implementation without repeated approval; no test suites, paid embedding/model samples or publication.

- User-facing default is one “Prepare story library” action: automatically build initially, resume matching failures, no-op for a ready unchanged profile, or reembed when the embedding profile changes. Account/model fields and deliberate full rebuilding live under Advanced.
- Reembed: clone active completed technique/source metadata without vectors; pin source version, target embedding account/model/endpoint. Never call analysis, synthesis, writing or QA for this operation. Existing unindexed source articles remain outside this clone, with visible coverage.
- Keep full library rebuilding as a separate explicit UI action. Share vector-phase batching/retry so successful embedding batches are reused even after a full rebuild's embedding phase fails.
- Queue only one index job at a time; bind request IDs to operation/source/target. Reject stale source activation/retry rather than overwrite a newer active index. Existing story runs keep their original index reference.
- Persist normalized vector batches in per-job AppSetting cache keys and compact progress in index.settings; validate count, dimensions, finite/nonzero values and unchanged material fingerprint. Clean batch cache only when atomically completing and activating the index. Failed work retains cache.
- Expose active vs configured embedding profiles, library/index source counts, job mode/progress and usage. Save changed UI values before actions; provide explicit retry separately from creating a new target job.
- Pin embedding endpoint for new builds/queries without storing keys in job metadata. No changes to story/translation prompts or automatic source collection.
- Compile Python, frontend typecheck/build, independent static review and read-only local health; no paid operations are automatically queued. Prepare Windows 1.1.15 private release with the same migrated DB and Python bootstrap.

Implementation notes:
- One main preparation action and Advanced disclosure are implemented. Stali account selection fills its supported small embedding model; custom models remain editable.
- Every accepted preparation request, including resume and no-op, binds request/source/target/result in an atomic audit transaction. Retry reuses matching failures across model switches. Resumed older jobs are prioritized in status rather than hidden by newer failed jobs.
- Legacy indexes without a pinned endpoint require one vector refresh before no-op eligibility. Newly pinned indexes keep their endpoint for subsequent story queries; changing the account endpoint prepares a separate target index.
- Independent static review completed; important findings were corrected. Per user instruction, no test suite, paid embedding/model call or publication is used for verification.
