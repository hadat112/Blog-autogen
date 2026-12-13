# Release packaging

End users need Internet for first install. Windows installer automatically supplies missing Python 3.11; macOS users install Python 3.11 first. They do not need Node, pnpm or uv.

## Build machine

Use Python 3.11, uv, pnpm and Node 24 (`nvm use`). Vite also supports Node 20.19 or >=22.12.

```sh
.venv/bin/python packaging/release_builder.py --platform all
```

The two `.command` wrappers remain available for individual platforms. Both archives use the current project version; packaging never auto-bumps source/lock versions. Update pyproject.toml, uv.lock and frontend/package.json together when preparing the next version. Existing archives are never overwritten; use another output folder if rebuilding the same version.

The builder installs frontend dependencies with the frozen pnpm lock, builds the frontend, exports runtime Python requirements from uv.lock, stages both archives and only exposes completed ZIPs. Each includes a release manifest with version, source commit, file hashes and whether private data was included.

## Public release

Only allowlisted application folders, studio_worker, compiled frontend, default config resources, installers/run scripts, runtime check, locked requirements and documentation are included. Runtime DBs, config.yaml, credentials, .env, virtual environments, logs and bytecode are excluded.

## Explicit private transfer

```sh
.venv/bin/python packaging/migrate_release_data.py --incoming-db story_autogen.db --studio-db var/story_autogen.db --output /private/tmp/story-prepared.db
.venv/bin/python packaging/release_builder.py --platform all --data-db /private/tmp/story-prepared.db --config config.yaml --checkpoint-db var/studio-checkpoints.db
```

The incoming DB owns the business records; missing supporting accounts/pipelines and existing Studio records/index are retained from the current DB. Migration matches source content hashes before accepting transferred vectors, preserves all incoming source articles, and never calls a model. Additional articles outside the existing index stay stored but are not falsely reported as embedded.

`--data-db` explicitly includes its SQLite backup in var/story_autogen.db. Optional private config/checkpoints require that flag. These ZIPs contain real account credentials and must remain private. Extract into a NEW folder; do not overlay an existing running installation. The installer preserves the supplied DB and settings.

## Install and run

Windows: double-click install_windows.bat, then run.bat. Missing Python 3.11 is installed via a pinned Astral uv binary with architecture-specific archive/executable checksum verification into the Windows user profile without changing system Python/PATH; existing Python 3.11 is reused. GitHub/Astral download access is required for bootstrap. Mac: install Python 3.11, right-click install_mac.command > Open, then run_mac.command. Keep the terminal open. Ctrl+C stops the app and worker.

Installer uses requirements-release.txt, installs the local package without re-resolving runtime dependencies, and verifies the full Studio stack. Run scripts locate the project correctly from either a source checkout or release root. Launcher owns port reservation and SIGINT/SIGTERM cleanup; the browser opens after API and worker readiness. A missing/dead worker stops the API with an error rather than leaving a nonfunctional page. Versioned SQLite DBs are backed up before pending migrations.

Worker readiness matches a fresh heartbeat to a UUID generated for each launcher invocation and passed through `STORY_AUTOGEN_WORKER_INSTANCE_ID`. Both heartbeat writers retain that UUID. PID is diagnostic only: Windows virtual-environment redirectors can have a different PID from the Python process executing the worker. Keep the instance check and heartbeat freshness check when updating the launcher.

See TRANSFER_DATA.txt for moving data without re-embedding. External AI/embedding endpoints still require valid credentials and network access; localhost refers to the destination machine.

## Verification

This delivery follows the user's no-tests instruction: Python compilation, shell syntax, runtime imports, frontend typecheck/build, archive inspection and static review. Windows batch scripts are statically reviewed on the Mac build host; Windows execution is not claimed. Do not call production AI or publish posts as packaging checks.
