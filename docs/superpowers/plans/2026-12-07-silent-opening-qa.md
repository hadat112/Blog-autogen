# Silent opening QA implementation plan

**Goal:** Automatically review and improve title and hook without a reader-facing quality panel.

**Spec:** `docs/superpowers/specs/2026-12-07-silent-opening-qa-design.md`

**Architecture:** Add a bounded opening-only LangGraph flow alongside the legacy graph. Keep durable artifact caching and use prefix-only replacement for repairs. Preserve internal diagnostics and existing user approval.

**Tech stack:** Python 3.11, LangGraph, SQLite, React, Playwright.

## Task 1: Opening workflow and contracts

- [x] Add failing runner tests for pass/no repair, repair/recheck/body preservation, capped repeated repair and saved-step retry.
- [x] Add validator tests rejecting contradictory status, invalid issue fields and empty repaired openings.
- [x] Implement `validate_opening_qa`, `opening_view`, `apply_opening_repair` in `studio_worker/outputs.py`.
- [x] Add `create_opening_graph` in `studio_worker/graph.py`; retain `create_graph` for old reviews.
- [x] Update `studio_worker/runner.py` with compact QA/repair prompts, new checkpoint namespace, internal history, and legacy review resume fallback.
- [x] Update prompt/rubric versions, provider budgets and API history extraction.
- [x] Run `.venv/bin/python -m pytest tests/studio -q`.

## Task 2: Reader interface and verification

- [x] Add Playwright checks that legacy QA results and active QA step names stay hidden.
- [x] Remove Quality review panel and third grid column, keep collapsed diagnostics and generic running status.
- [x] Run full backend suite with an isolated database, frontend typecheck, production build and Story Studio Playwright tests.
- [x] Review diff for body corruption, cache/checkpoint collisions, legacy review compatibility, malformed model responses and accidental reader-facing QA details.
- [x] Commit the complete change once. Refresh only our application processes if running, without touching the user's router.

Verification: 365 backend tests passed, 3 skipped; 6 browser tests passed, 1 real-provider test skipped; TypeScript check and production build passed. Reviewer found no important issues in context isolation, bounded repair, prefix preservation, cache/checkpoint compatibility or legacy resume.
