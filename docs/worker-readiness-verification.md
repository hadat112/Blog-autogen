# Worker readiness fix — 2026-12-09

The launcher now passes a per-launch UUID to the worker and accepts only a matching heartbeat less than 15 seconds old. Both heartbeat writers retain the UUID. This removes the dependency on equal redirector and worker PIDs on Windows. The existing release builder copies both changed source files into future archives; existing ZIPs are unchanged.

Verification on macOS:

- Regression tests failed before implementation; all 7 now pass.
- Worker and readiness tests together: 9 passed.
- Temporary SQLite database, port 8001: launcher reported API and worker ready, stayed running beyond 60 seconds, and Ctrl+C returned exit code 0 with API and worker stopped.
- Full suite: 360 passed, 3 skipped, 12 failed. All 12 failures below also occur in an isolated archive of unmodified HEAD.
- Unmodified HEAD: 352 passed, 3 skipped, 13 failed; its additional `tests/api/test_api_basic.py::test_read_root` failure occurs in the archive without the locally built frontend assets.
- `git diff --check` passed.

Existing failures shared with unmodified HEAD:

- `tests/db/test_migrations.py::test_migration_upgrades_current_schema_backs_up_and_is_repeatable`
- `tests/studio/test_api.py::test_full_http_workflow_with_worker`
- `tests/studio/test_api.py::test_failed_build_retry_uses_corrected_settings_and_is_idempotent`
- `tests/studio/test_indexing.py::test_writer_cards_are_synthesized_across_sources`
- `tests/studio/test_indexing.py::test_retry_retains_one_source_snapshot_when_archive_changes`
- `tests/studio/test_runner.py::test_completed_graph_survives_worker_restart`
- `tests/studio/test_runner.py::test_user_revision_generates_new_version_preserving_first`
- `tests/studio/test_runner.py::test_review_resumes_persisted_graph_without_model_calls`
- `tests/studio/test_runner.py::test_selected_writing_account_is_separate_from_pinned_embedding_account`
- `tests/studio/test_runner.py::test_opening_qa_is_blind_and_repairs_only_prefix_with_fresh_recheck`
- `tests/studio/test_runner.py::test_opening_repairs_are_bounded_and_residual_issues_are_internal`
- `tests/studio/test_runner.py::test_failed_opening_check_resumes_without_rewriting`

Native Windows execution and a new release build were not performed on this Mac. Regression coverage accepts matching instance IDs regardless of PID, rejects old/missing instance IDs and expired/future/malformed heartbeats, and exercises both heartbeat writers against a temporary database, including standalone worker use without an instance ID.
