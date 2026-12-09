STORY AUTOGEN - WINDOWS RELEASE

1. Extract the complete ZIP into a NEW folder.
2. Double-click install_windows.bat. It reuses Python 3.11 when present.
3. If Python 3.11 is missing, it automatically downloads a user-local runtime
   through Astral uv, then continues installation. No manual Python/PATH setup
   is required; other installed Python versions are preserved.
4. Wait for Install complete. No Node.js, pnpm or uv is needed on this machine.
5. Run run.bat. Keep the terminal open. Ctrl+C stops API and Studio worker.
6. Open http://127.0.0.1:8000 if the browser does not open automatically.

Installation uses locked requirements-release.txt and checks backend, LangGraph,
SQLite checkpointer, NumPy and telemetry. Internet/PyPI access is required on
first install, including GitHub/Astral access when downloading Python. If installation fails, read the error and run it again. Do not
copy .venv between machines; recreate it with the installer.

Data: var/story_autogen.db contains accounts, sources, Studio stories, vectors,
translations and publication receipts. The installer never resets this data.
A private prepared release already contains its migrated DB: do not replace it
with the older version-12 DB. See PRIVATE_DATA.txt if present.

Automatic collection of additional source articles defaults to OFF. The existing
library is retained. New generated stories, translations, usage, receipts and
recovery checkpoints continue to be stored.

The launcher waits for the worker before opening the browser. It stops the API
if the worker crashes, and backs up a versioned DB before pending schema upgrades.
If port 8000 is occupied, stop the old app instead of starting a second copy.

For transfer/embedding details, read TRANSFER_DATA.txt. A localhost embedding
router still refers to this machine. Existing vectors do not need rebuilding,
but semantic queries require access to the same embedding model/provider.

A sent publication may finish after cancellation. Reconcile unknown WordPress
results before retrying. Do not share private releases containing accounts/keys.
