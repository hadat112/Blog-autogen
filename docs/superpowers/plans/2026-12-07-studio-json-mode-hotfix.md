# Studio planning HTTP 400 hotfix

The latest two user runs failed at `novelty_assessment` with DeepSeek HTTP 400. Its custom independent scorer prompt lacked the word JSON while the provider requested `response_format=json_object`, contrary to DeepSeek's JSON-mode contract. The other builders included JSON and completed normally.

- Add an explicit JSON instruction to the scorer and a copy-on-write provider guard for all structured requests.
- Per the user's follow-up, temporarily bypass repetition scoring, rerolls, fingerprinting and history opening checks using `NOVELTY_ENABLED = False`; retain the implementation for later use.
- Keep RAG technique retrieval, normal outline generation, Part 1/Part 2 writing and blind title/hook QA. Reuse saved candidates/outlines and do not restart successful steps.
- Compile changed modules, reload the app and resume only the latest failed user run. Do not publish it, create a benchmark run or execute test suites.

The resumed user run exposed a second configuration problem: DeepSeek consumed all 16,000 completion tokens as reasoning, leaving no story. Studio now explicitly disables thinking on all direct DeepSeek structured calls, including drafting. Malformed JSON or empty non-truncated output on short outline/opening-QA/repair calls receives at most one automatic retry, with a separate attempt/usage record. Full drafts and truncated completions are not silently retried.

Prompt version: studio-v5.3. Earlier duplicate/failed user runs remain unchanged.

The next successful model response exposed a strict-length rejection: the writer supplied Part 1 at 1,731 words. Cache parsed draft output before composition and add `story_parts.fit_first_part`: for an out-of-range first installment, select a nearby existing paragraph/sentence boundary around 1,000 words. The short selector returns only a boundary ID, with deterministic nearest-boundary fallback; no full-story regeneration. Preserve caption/prefix/full-story invariants. Adapt the target only when the actual full text is too short to support the requested first installment and a continuation.

Worker failure reporting now uses the latest attempt and the actual validation error, rather than an old failed attempt's unrelated error. Malformed JSON responses are retained only in local `var/studio-response-errors` diagnostics, never in telemetry.

Recovered existing user run `c147fa65-9db9-4355-871b-bdfbd87b4429`: awaiting_review, Part 1 997 words, Part 2 1,623 words, full 2,620 words; caption equals Part 1, the full story equals both parts joined, final opening QA passed and repetition scoring is disabled. No test suite or publication was performed.

Independent static review identified structurally invalid writer JSON could poison the raw-draft cache. Validate required fields before caching and evict an invalid cached field shape on retry; keep structurally valid output for length adjustment.
