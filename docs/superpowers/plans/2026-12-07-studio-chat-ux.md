# Story Studio chat UX implementation plan

**Goal:** A compact chat workspace with an independently scrolling reader and always-visible composer/approval.

**Spec:** `docs/superpowers/specs/2026-12-07-studio-chat-ux-design.md`

**Architecture:** Route-specific flex sizing in `Layout.tsx`; page-owned modal, history and composer state; extracted native `StudioDialog` and library settings components. Reuse API contracts, theme tokens and copy controls.

**Tech stack:** React, TypeScript, Tailwind, native dialog, Playwright. No new dependencies or backend changes.

## Task 1: Verify user-facing behavior

- [x] Adapt existing Story Studio tests to the shared Message composer and writing-options/settings dialogs.
- [x] Add long-story tests at desktop/mobile sizes checking actual scroll geometry and approval clickability.
- [x] Add keyboard, message retention, request error and modal Escape/focus tests.
- [x] Run new tests and confirm missing layout/composer behavior fails.

## Task 2: Implement workspace

- [x] Update `frontend/src/components/Layout.tsx` only for the Studio route to fill its viewport.
- [x] Add `StudioDialog.tsx` with native focus and Escape behavior; extract `StudioSettings.tsx` for library/provider controls.
- [x] Reshape `StoryStudio/index.tsx` into compact toolbar, history, scrollable conversation and composer/footer. Preserve title/hook/content copy actions and hide QA.
- [x] Keep per-story unsent messages, durable revision messages, idempotent retries and synchronous double-send prevention.
- [x] Run frontend typecheck, production build and complete Playwright suite; review desktop/mobile screenshots.
- [x] Request independent code review, resolve important findings, commit once and refresh served assets.

## Delivery notes

- Implemented the chat workspace, modal controls, per-story composer text and fixed approval footer. New stories default to 3,000 words per the user's follow-up.
- Independent review found a trailing-slash layout mismatch; pathname normalization now covers both Studio URLs.
- A focused Studio browser run passed 10 tests with the real-provider test skipped. A later full run had 36 passes, 1 skip, a mobile browser-context teardown timeout and an intermittent per-story input retention failure. The input handler now captures the text before scheduling its state update; this last fix and pathname/default changes were not retested.
- The user explicitly requested no more tests and will manually check the interface. Further test runs were stopped. Production assets are rebuilt for local use.
