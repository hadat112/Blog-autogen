# Studio distribution cancellation and progress

Implement directly in the existing authorized branch. User requests autonomous completion and no test suites/paid samples.

- Add per-language, per-destination and source-version-scoped Cancel all actions. Completed translations/receipts remain intact. Queued work cancels immediately; in-flight work cooperatively stops further requests. A sent WordPress request must retain its confirmed receipt or unknown outcome.
- Cancel a shared translation only when no remaining destination consumes it, unless its language job or Cancel all was explicitly cancelled. Explicit retry/submission can resume cancelled work; request-ID replay cannot cancel newly resumed work.
- Persist real per-job/per-step timestamps, source/output word counts, completion durations and saved-result reuse. Browser timers count from actual start and stop at completion/failure/cancellation. Show all planned steps, current step and completed durations.
- Migration 15 adds progress JSON to both distribution models. Worker progress writes must not resurrect cancelled status.
- Verify Python compilation, TypeScript, frontend build and independent static review. Deploy locally after safe interruption of existing jobs; no AI/publication samples.


Execution complete: cancellation endpoints and cooperative guards, version-scoped cancellation, explicit resume dependencies, durable progress timelines and word counts implemented. Copy link sits beside each Open post action. Migration 15 applied locally. Python compilation, TypeScript checking, frontend production build and independent static review passed; four review findings were fixed. No test suites, paid AI calls or live publication samples were run. Existing completed posts remain unchanged; old jobs display available word counts and explicitly unavailable timing rather than fabricated timestamps.
