#!/bin/bash

# Used from packaging/mac/ in the source tree and from the root of a release.
set -u

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/pyproject.toml" ]; then
  PROJECT_ROOT="$SCRIPT_DIR"
elif [ -f "$SCRIPT_DIR/../../pyproject.toml" ]; then
  PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
else
  echo "ERROR: Could not find pyproject.toml. Run this installer from the extracted release folder."
  printf "\nPress Enter to close..."
  read -r
  exit 1
fi

VENV_PYTHON="$PROJECT_ROOT/.venv/bin/python"

pause_before_exit() {
  printf "\nPress Enter to close..."
  read -r
}

fail() {
  echo
  echo "INSTALL FAILED: $1"
  echo "Nothing was marked as complete. Check Python and your Internet/PyPI connection."
  echo "Do not use sudo; run install_mac.command again after fixing the problem."
  pause_before_exit
  exit 1
}

cd "$PROJECT_ROOT" || fail "Could not enter the project folder."
echo "Story Autogen macOS installer"
echo "Project: $PROJECT_ROOT"
echo

PYTHON=""
for candidate in "$VENV_PYTHON" python3.11 python3; do
  if "$candidate" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
[ -n "$PYTHON" ] || fail "Install Python 3.11.x and run the installer again."
if [ -d "$PROJECT_ROOT/.venv" ] && [ ! -x "$VENV_PYTHON" ]; then
  fail "This .venv was moved or is incomplete. Rename .venv and rerun; keep var/ and config.yaml."
fi
if [ -x "$VENV_PYTHON" ]; then
  "$VENV_PYTHON" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' || fail "Move the older .venv aside and rerun this installer."
else
  "$PYTHON" -m venv "$PROJECT_ROOT/.venv" || fail "Could not create .venv."
fi

echo "Upgrading pip, setuptools, and wheel..."
"$VENV_PYTHON" -m pip install --upgrade pip setuptools wheel || fail "Could not install packaging tools. The network may not reach PyPI."

if [ -f requirements-release.txt ]; then
  echo "Installing locked release dependencies..."
  "$VENV_PYTHON" -m pip install -r requirements-release.txt || fail "Locked dependencies could not be installed."
  "$VENV_PYTHON" -m pip install --no-deps --no-build-isolation --editable "$PROJECT_ROOT" || fail "Application install failed."
else
  [ ! -f release-manifest.json ] || fail "requirements-release.txt is missing; extract the complete release again."
  echo "Installing source checkout dependencies..."
  "$VENV_PYTHON" -m pip install --editable "$PROJECT_ROOT" || fail "Project dependencies were not installed."
fi

RUNTIME_CHECK="$PROJECT_ROOT/release_check.py"
[ -f "$RUNTIME_CHECK" ] || RUNTIME_CHECK="$PROJECT_ROOT/packaging/release_check.py"
"$VENV_PYTHON" "$RUNTIME_CHECK" || fail "Runtime checks failed; review the missing modules above."
echo "Existing var/ and account/settings files were preserved."

echo
echo "Install complete. You can now double-click run_mac.command."
echo "The app will open at http://127.0.0.1:8000."
pause_before_exit
exit 0
