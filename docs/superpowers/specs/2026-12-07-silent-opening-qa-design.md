# Silent title and hook QA

User scope: evaluate only the title and hook, automatically fix weak openings, and keep QA out of the reader interface. Existing authorization to complete work without further approval applies.

Flow: retrieve techniques → outline and draft → opening QA → at most two opening repairs, each followed by QA → human review of the final story. No source comparison, draft summary embedding or whole-story QA runs in this workflow. The legacy graph remains available for resuming previous human review checkpoints.

QA is an independent, stateless reviewer call with its own system prompt. It receives only title, exact hook and language, never the writing prompt, outline, story body, brief, RAG, author reasoning, earlier QA or repair history. Each recheck starts fresh. It checks concrete narrative detail, clear relationships, curiosity, readability for older Facebook readers and title/hook complementarity as a first-time reader. It cannot certify consistency with an unseen body. The separate repair call receives the plot to preserve truthfulness. A single structured result identifies issues against title or hook. Malformed results fail validation instead of silently passing.

Repair returns only title and hook. The backend replaces the exact opening prefix and preserves every remaining character of the body. Caption always matches the final hook. QA runs again after each repair. After two repairs the latest version is presented, with any remaining issues recorded internally; this is a bounded editorial heuristic, not a guarantee of engagement.

Artifacts, attempts, telemetry and QA history remain available for debugging. Version prompts and rubric, and use a separate checkpoint namespace to avoid resuming old node topology in the new graph. Existing completed stories stay unchanged. The reader loses the Quality review panel, QA history and raw step names. Usage and audit remain collapsed diagnostics. Human approve/request revision remains available.

Verification: passing QA skips repair; failing QA repairs only the opening and rechecks; repeated failures stop after two repairs; malformed QA/repair is rejected; worker restarts reuse saved results; old review checkpoints still resume; desktop/mobile UI keeps copy and approval controls without revealing QA state.
