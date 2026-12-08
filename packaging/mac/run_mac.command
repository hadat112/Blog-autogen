#!/bin/bash

# Used from packaging/mac/ in the source tree and from the root of a release.
set -u

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/pyproject.toml" ]; then
  PROJECT_ROOT="$SCRIPT_DIR"
elif [ -f "$SCRIPT_DIR/../../pyproject.toml" ]; then
  PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
else
  echo "ERROR: Could not find pyproject.toml. Run this file from the extracted release folder."
  printf "\nPress Enter to close..."
  read -r
  exit 1
fi

VENV_PYTHON="$PROJECT_ROOT/.venv/bin/python"
LAUNCHER="$PROJECT_ROOT/app_launcher.py"
[ -f "$LAUNCHER" ] || LAUNCHER="$PROJECT_ROOT/packaging/app_launcher.py"

pause_before_exit() {
  printf "\nPress Enter to close..."
  read -r
}

cd "$PROJECT_ROOT" || {
  echo "ERROR: Could not enter project root: $PROJECT_ROOT"
  pause_before_exit
  exit 1
}

echo "Starting Story Autogen from: $PROJECT_ROOT"
echo "URL: http://127.0.0.1:${STORY_AUTOGEN_PORT:-8000}"
echo "Keep this Terminal open. Ctrl+C stops the app and Studio worker."
echo

if [ ! -x "$VENV_PYTHON" ]; then
  echo "ERROR: The project virtual environment is missing."
  echo "Run install_mac.command first, then run this file again."
  pause_before_exit
  exit 1
fi

if ! "$VENV_PYTHON" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
  echo "ERROR: Python 3.11 is required. Recreate .venv with install_mac.command."
  pause_before_exit
  exit 1
fi
if [ ! -f "$LAUNCHER" ]; then
  echo "ERROR: Application launcher is missing. Extract the complete release."
  pause_before_exit
  exit 1
fi

"$VENV_PYTHON" "$LAUNCHER"
status=$?

echo
if [ "$status" -eq 130 ]; then
  echo "Story Autogen stopped by Ctrl+C."
else
  echo "Story Autogen stopped with exit code $status."
  [ "$status" -eq 0 ] || echo "Review the error above and run install_mac.command if dependencies are missing."
fi
pause_before_exit
exit "$status"
