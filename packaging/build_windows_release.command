#!/bin/bash
set -eu
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
for release_python in "$PROJECT_ROOT/.venv/bin/python" python3.11 python3; do
  if "$release_python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' >/dev/null 2>&1; then
    exec "$release_python" "$SCRIPT_DIR/release_builder.py" --platform windows "$@"
  fi
done
echo "Python 3.11.x is required on the build machine."
exit 1
