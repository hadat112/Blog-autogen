# Story Studio chat workspace

User scope: give long stories their own scroll area, shorten the top controls into popups, merge new-story and revision requests into one chat input, and keep approval visible. Existing authorization to complete work without more questions applies.

The Studio route fills the available app viewport below the global navigation. A compact toolbar opens writing options and AI/library settings in native modal dialogs. Recent stories stay in a separately scrolling desktop sidebar and a History dialog on mobile. No other route changes its scrolling behavior.

New stories default to 3,000 target words; the writing-options dialog can override that target. Existing story payloads retain their original target. Both `/story-studio` and `/story-studio/` receive the constrained workspace layout.

The center contains a scrollable conversation: original brief, latest story with title/hook/content copy actions, earlier versions on demand and collapsed diagnostics. A fixed flex footer outside that scroll area contains one composer and an Approve draft action. Start a new story by typing an idea; when a draft awaits review, the same composer sends revision instructions. Enter sends, Shift+Enter inserts a newline, and IME composition must never submit. Running, failed and approved states disable inappropriate actions and explain the next action. Approval never depends on composer text.

Preserve unsent messages per selected story, clear only the submitted message after success and retain it after errors. Keep stable request IDs for retries and guard double sends synchronously. Show submitted revision messages from durable audit events; only the newest story is expanded to avoid rendering entire copies repeatedly. Request errors remain visible near the composer.

Dialogs support keyboard focus trapping, Escape, close buttons and return focus. Viewport sizing uses the app's dvh container; mobile footer includes safe-area padding. All controls remain reachable at 390px width and short viewport heights; the story area may become smaller while the composer stays visible. Existing theme tokens and typography remain consistent with the app.

Tests cover long-story independent scrolling and visible approval at 1440px and 390px, shared composer creation/revision, Enter/Shift+Enter/IME, unsent input across story switches, failed-send retention, and modal keyboard behavior. Existing copy, approval, index settings and hidden-QA tests continue to pass.
