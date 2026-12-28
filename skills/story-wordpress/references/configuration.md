# Installation and user configuration

Read for first use, account/pipeline changes, or missing dependencies. This folder is the complete distribution: copy `story-wordpress/` into the host's skill directory. For Codex, the usual location is `~/.codex/skills/story-wordpress/` (or `$CODEX_HOME/skills/story-wordpress/` if configured). Other agents use their own skill-loading mechanism. No app, server, Node or database is needed.

## Python environment

Resolve the actual installed directory. In the examples, `/installed/skill` stands for that directory; replace it, do not create that literal path. Check `python3 --version` (3.10 or newer), then:

```bash
python3 /installed/skill/scripts/story_wp.py doctor
```

`doctor` returns JSON with `ready`, Python version and missing imports. A successful CLI exit alone does not mean `ready:true`. If dependencies are missing, create an environment used only by this skill:

```bash
python3 -m venv /installed/skill/.venv
/installed/skill/.venv/bin/python -m pip install -r /installed/skill/requirements.txt
/installed/skill/.venv/bin/python /installed/skill/scripts/story_wp.py doctor
```

On Windows use `py -3 --version`, `py -3 -m venv C:\installed\skill\.venv`, then `C:\installed\skill\.venv\Scripts\python.exe -m pip install -r C:\installed\skill\requirements.txt`. Use that interpreter for subsequent commands. Install dependencies only during setup, not every time a post is requested. Do not install globally or reuse an unrelated application's environment.

Examples below use `python` to mean this checked interpreter. Quote paths with spaces. Invoke subprocesses with argument lists when possible; do not interpolate article text or passwords into shell commands.

## Persistent files

Default directory: `~/.config/story-wordpress/`. `STORY_WORDPRESS_CONFIG_DIR` overrides it for another location or tests. Only the CLI reads/writes these files:

- `config.json`: version 1, public WordPress accounts and pipelines.
- `secrets.json`: application passwords by account ID, separate from pipeline configuration. It is a local plaintext file with owner-only permissions where supported, not encrypted storage.

Never copy secrets into the skill bundle, translation prompts, logs or subagent requests. Read-only list/resolve commands do not initialize an empty configuration directory. File updates are atomic individually; this small tool expects one configuration writer at a time.

## Command results

All operation results are JSON on stdout:

```json
{"ok":true,"data":{},"warnings":[]}
```

Errors have `ok:false` and `error.code`/`error.message`, with safe candidates when ambiguous. Exit 2: invalid input/config. Exit 3: definite operation failure. Exit 4: uncertain publication, stop before posting again. `--help` prints command usage.

## WordPress accounts

Collect ID, name, website URL, username and **WordPress application password**, not an AI credential. Use a permission-restricted temporary JSON input or stdin, not a password flag. Example account payload:

```json
{"id":"wp-main","name":"Main website","url":"https://example.org/blog","username":"editor","application_password":"USER_SUPPLIED_APPLICATION_PASSWORD"}
```

The example password is documentation only. Replace it with the user's actual credential through their available secure input mechanism. An interactive user may enter it without echo using this command (replace the interpreter, path, site and username as needed):

```python
import getpass, json, subprocess, sys
payload = {"id":"wp-main", "name":"Main website", "url":"https://example.org/blog", "username":"editor"}
payload["application_password"] = getpass.getpass("WordPress application password: ")
subprocess.run([sys.executable, "/installed/skill/scripts/story_wp.py", "account", "save", "--input", "-"], input=json.dumps(payload), text=True, check=True)
```

For an existing protected file supplied by the user:

```bash
python /installed/skill/scripts/story_wp.py account save --input /temporary/account.json
python /installed/skill/scripts/story_wp.py account list
python /installed/skill/scripts/story_wp.py account check wp-main
python /installed/skill/scripts/story_wp.py categories wp-main
```

Save returns a public account and never echoes the password. For updates, send the full account fields with the same ID; omit `application_password` to retain the existing password. `secret_ref` is an output-only field and must not be included in save input. Site URLs retain subdirectories but cannot include query strings, fragments or embedded credentials.

`account check` checks authenticated WordPress identity. Publication still depends on that account's post/media permissions. `categories` returns ID/name pairs including empty categories and follows pagination. If a selected category is not in the returned list, ask for a valid one before saving the pipeline. Category can be null to use WordPress's default category.

## Pipelines

Ask for only missing information: name/alias, target language, account, optional category, optional custom prompt and posting status. Propose `publish` visibly during first-time setup unless the user requests `draft`. Preserve an existing pipeline's status unless asked to change it.

```json
{"id":"cz-stories","name":"Czech stories","aliases":["Séc","CZ"],"account_id":"wp-main","language":"Czech","category_id":7,"status":"publish"}
```

The omitted prompt is copied from [default-prompt.txt](default-prompt.txt) into user config. To customize it, add a nonempty `prompt` string to the payload; later runs use that saved prompt without an AI API call. For an update, use the full public pipeline returned by `resolve`/`list`, change the requested fields, and retain its existing prompt.

```bash
python /installed/skill/scripts/story_wp.py pipeline save --input /temporary/pipeline.json
python /installed/skill/scripts/story_wp.py pipeline list
python /installed/skill/scripts/story_wp.py resolve "Séc"
```

Fields: ID, name, aliases (list), account_id, language, prompt, category_id (positive integer or null), status (`publish`/`draft`). Do not add `concurrency`, AI accounts or a model name. IDs are stable alphanumeric/hyphen/underscore identifiers. Names/aliases are matched with casefold and normalized whitespace; accents remain meaningful. Names, aliases and IDs cannot ambiguously identify different pipelines. A language may be shared: `Czech` then requires a more specific pipeline, while a unique alias such as `Séc` runs directly.

After successful first-time setup, resume the user's original translation/publication request. Do not finish merely by saying configuration is ready.

## Removal

```bash
python /installed/skill/scripts/story_wp.py pipeline delete cz-stories
python /installed/skill/scripts/story_wp.py account delete wp-main
```

Only remove records the user asked to remove. An account still referenced by a pipeline cannot be deleted; move/delete those pipelines first. No command imports existing app credentials or accesses an app database.
