# Automatic novelty implementation plan

**Goal:** Automatically select a fresh drama angle and reduce repeated plots without asking the reader to choose.

**Spec:** `docs/superpowers/specs/2026-12-07-studio-novelty-design.md`

- [x] Add `studio_worker/novelty.py` for bounded fingerprint validation, stable history projection, lazy embedding reuse, compact independent scoring, motif metrics and candidate/outline selection.
- [x] Integrate planning into uncached new-story outlines, preserving user revision intent and old saved steps. Store fingerprints and provenance with the revision.
- [x] Add local title/hook repetition issues to the existing repair loop while keeping the QA context blind and the independent response in artifacts.
- [x] Version prompts and provider budgets; include compact novelty metrics in durable audits and privacy-safe spans.
- [x] Compile changed Python modules, review independently, refresh only our worker/application, document limits and commit once. No test suite, paid generation or publishing during implementation.

Delivery: Python modules compiled and whitespace checks passed. Independent static review found the revision-outline preservation gap; corrected the prompt to preserve cast, conflict, events and ending except explicit user changes. No tests, paid generation, publication or startup history backfill were run. Novelty metrics describe planned fingerprints; they do not certify every detail of the generated body. Residual risk after the bounded planning loop is retained internally.
