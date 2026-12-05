# Packaging Guide

Goal: create a simple zip package for non-technical users. End users only need Python, a browser, and an internet connection for the first install. They do not need Node.js or a code editor.

## 1. Build Machine Requirements

Check versions:

```bash
python3 --version
node --version
pnpm --version
```

Required:

- Python 3.11.x
- Node 20.19+ or 22.12+
- pnpm

If you use `nvm`, run:

```bash
nvm use
```

## 2. Build Windows Release

Run this on your Mac or development machine:

```bash
./packaging/build_windows_release.command
```

Output:

```text
release/StoryAutogen-Windows-v<MAJOR.MINOR.PATCH>.zip
```

Send this zip to Windows users.

## 3. Build macOS Release

Run:

```bash
./packaging/build_mac_release.command
```

Output:

```text
release/StoryAutogen-Mac-v<MAJOR.MINOR.PATCH>.zip
```

Send this zip to Mac users.

## 4. Windows End-User Steps

User requirements:

- Windows 10 or Windows 11
- Python 3.11.x
- Internet connection for first install
- Browser

Steps:

1. Extract the versioned `StoryAutogen-Windows-v<MAJOR.MINOR.PATCH>.zip`.
2. Double-click `install_windows.bat` once.
3. Double-click `run.bat` to start the app.
4. Keep the black terminal window open.
5. Open `http://127.0.0.1:8000` if the browser does not open automatically.

## 5. macOS End-User Steps

User requirements:

- macOS
- Python 3.11.x
- Internet connection for first install
- Browser

Steps:

1. Extract the versioned `StoryAutogen-Mac-v<MAJOR.MINOR.PATCH>.zip`.
2. Right-click `install_mac.command`, then choose `Open`.
3. Right-click `run_mac.command`, then choose `Open`.
4. Keep the Terminal window open.
5. Open `http://127.0.0.1:8000` if the browser does not open automatically.

## 6. Packaging Files

```text
packaging/
  build_windows_release.command  Builds the Windows zip from Mac/dev machine
  build_mac_release.command      Builds the macOS zip from Mac/dev machine
  app_launcher.py                Starts the backend and opens the browser
  windows/install_windows.bat    Installs dependencies for Windows users
  windows/run.bat                Starts the app for Windows users
  mac/install_mac.command        Installs dependencies for Mac users
  mac/run_mac.command            Starts the app for Mac users
  legacy/                        Old setup scripts, normally not used
```

Notes:

- `build_*.command` files are for the person creating release zips.
- `.bat` files inside `packaging/windows/` are for Windows users after they receive the zip.

## 7. Release Zip Contents

Included:

```text
app/integrations/
app/services/
app/api/
app/domain/
app/db/
frontend/dist/
prompts.txt
pyproject.toml
app_launcher.py
install/run script
user README
```

At runtime the app creates `var/uploads/` for pending featured images and `var/backups/` for pre-migration SQLite backups. Release archives must include neither the developer's runtime files nor credentials.

Excluded:

```text
venv/
.venv/
frontend/node_modules/
tests/
config.yaml
credentials.json
var/story_autogen.db
var/uploads/
var/backups/
*.log
```

## 8. Common Issues

Frontend build fails:

```bash
node --version
```

Use Node 20.19+ or 22.12+.

Windows says `python` is not found:

1. Install Python from `https://www.python.org/downloads/`.
2. Enable `Add Python to PATH` during installation.
3. Run `install_windows.bat` again.

macOS blocks a `.command` file:

1. Right-click the file.
2. Choose `Open`.
3. Confirm `Open` again if macOS asks.

Browser does not open automatically:

```text
http://127.0.0.1:8000
```

Port 8000 is already in use:

1. Close any terminal currently running the app.
2. Run the app again.
3. Restart the computer if the issue remains.

## 9. Release Verification

Before creating archives, run backend tests, frontend lint/build, and mocked Playwright journeys (`pnpm test:e2e`; run `pnpm test:e2e:install` once on a new build machine). Automated tests must not use production AI or WordPress accounts. After packaging, smoke-test legacy pipelines plus all four dedicated workflow routes with non-production accounts.
