# Release packaging, installation and runtime

User authorizes autonomous completion. Keep Python 3.11; no test suites, paid AI calls or sample publication.

- Replace duplicated build logic with one Python builder and thin platform wrappers. Export runtime requirements from uv.lock, include both app and studio_worker, compiled frontend, shared runtime check, migration guidance and a version manifest. Exclude runtime data/secrets, bytecode and virtual environments. Build both platforms from one version; do not auto-mutate project versions. Fail on existing artifacts before building; publish an archive only after it is complete.
- Installer/run scripts support source-tree and extracted-release paths, use Python 3.11 and recreate dependencies from requirements-release.txt in releases. Verify LangGraph/checkpointer, NumPy, telemetry and backend dependencies without initializing the user's DB or calling APIs. Keep var/config untouched. Explain moved virtual environments must be recreated.
- Launcher normalizes working directory, checks frontend/dependencies and port before launching work. It owns SIGINT/SIGTERM, disables Uvicorn signal replay and stops its child worker on every normal exit path. Monitor worker liveness/readiness; do not leave the API running silently with a dead worker. Browser opens after API+worker readiness. Run pre-migration SQLite backup for already versioned databases with pending migrations.
- Include release-specific transfer instructions: copy var/config while stopped, reinstall venv on target, retain active index, reconnect local embedding router. No automatic embedding rebuild or user-data inclusion in release ZIPs.
- Verify compilation, bash syntax, runtime imports, production frontend build, archive contents and independent static review. Windows batch scripts receive static review on this Mac; no claim of Windows execution. Existing live user jobs must not be interrupted to verify packaging.


## Added user-authorized data scope

- Incoming `story_autogen.db` is schema 12 with 142 articles. All 131 indexed source hashes match incoming articles. Preserve the existing 60 technique vectors and 131 source vectors without any embedding calls; retain the other 11 articles as source data without claiming they are indexed.
- Prepare a migrated DB from incoming business data, retain current Studio runs/revisions/translations/receipts/index and required accounts, and back up the live DB before replacement. Original supplied DB remains untouched.
- Disable automatic source-article collection by default in backend/schema/frontend and set the private transfer config to false. Keep saving new Studio stories, translations, attempts and recovery data. Exclude Studio publication copies from generic old-draft compaction.
- Explicitly build private transfer archives containing the prepared DB/config/checkpointer, clearly marked PRIVATE_DATA. Public builds continue excluding all runtime data. User specifically requests a final install/run-ready release for the other machine; no credentials are uploaded or sent elsewhere.


## Execution record

- Offline merge prepared schema 15, 142 source articles, 10 Studio runs/revisions, 2 translations and 2 delivery receipts. Preserved 60 technique vectors and 131 source vectors (3072 dimensions), verified unchanged. Incoming original SHA-256 unchanged; prior live DB saved under var/backups before atomic replacement.
- No AI, embedding, or publication calls were made for migration or verification. The 11 additional source articles remain available but unindexed.
- Static review identified missing executable states in the snapshot guard. Fixed index queued/running checks and pending automatic deliveries; offline DB locks now span snapshots and connections close explicitly. Final reviewer found no remaining Important/Critical issues.
- Python compilation, shell syntax, full runtime import check, frontend typecheck and whitespace checks passed. Private release artifacts will be built from the committed code and inspected before delivery. No Windows execution or test-suite run is claimed.
