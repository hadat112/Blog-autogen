# Facebook Part 1 implementation plan

**Goal:** Copy a suspenseful first installment around 1,000 words while preserving full-story content.

**Spec:** `docs/superpowers/specs/2026-12-07-studio-facebook-parts-design.md`

- [x] Add two-part composition/validation and a short-hook accessor; synchronize prefix-only repairs with Part 1 while preserving Part 2.
- [x] Add the Part 1 cliffhanger and target to planning/writing prompts. Keep one draft call and store split fields in revisions. Version prompts and retain saved-step compatibility.
- [x] Project short hooks into novelty history rather than long captions; omit duplicated caption text from revision writer context.
- [x] Replace the Hook panel/copy action with Part 1, word count and compact scrolling. Preserve full Content/Copy content; label legacy local excerpts.
- [x] Compile Python, typecheck/build frontend, review independently, refresh the app and commit once. No tests or live generation/publication.

Delivery: Python compilation, frontend type checking and production build completed. Independent static review identified that final word-count validation must remain enabled after hook repair; fixed by passing repair word limits and validating before caching each repair and before saving the final revision. No test suite, paid generation or publication was run. Existing saved stories remain unchanged and use a labeled UI-only opening excerpt.
