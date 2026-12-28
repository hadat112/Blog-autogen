"""Read-only release prerequisites, shared by installers and the launcher."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

MODULES = (
    'fastapi', 'uvicorn', 'requests', 'yaml', 'tqdm', 'sqlalchemy', 'multipart',
    'numpy', 'langgraph.graph', 'langgraph.checkpoint.sqlite',
    'opentelemetry.sdk.trace', 'opentelemetry.exporter.otlp.proto.http.trace_exporter',
    'httpx', 'mcp.server.mcpserver',
)


def project_root() -> Path:
    directory = Path(__file__).resolve().parent
    return directory if (directory / 'pyproject.toml').is_file() else directory.parent


def verify_runtime(root: Path | None = None) -> Path:
    root = root or project_root()
    if sys.version_info[:2] != (3, 11):
        raise RuntimeError('Python 3.11.x is required. Recreate .venv using the installer.')
    missing = []
    for module in MODULES:
        try:
            importlib.import_module(module)
        except Exception as error:
            missing.append(f'{module}: {type(error).__name__}: {error}')
    if missing:
        raise RuntimeError('Dependencies are missing or incompatible. Run the installer again.\n' + '\n'.join(missing))
    for name in ('app/api/main.py', 'studio_worker/worker.py', 'mcp_server/server.py', 'frontend/dist/index.html', 'pyproject.toml'):
        if not (root / name).is_file():
            raise RuntimeError(f'Release file missing: {name}. Extract the complete release into one folder.')
    return root


if __name__ == '__main__':
    try:
        root = verify_runtime()
        print(f'Python {sys.version.split()[0]}: OK')
        print('Backend, Studio worker, LangGraph, embeddings, telemetry and frontend: OK')
        print(f'Application folder: {root}')
        print('No database, account or embedding data was changed.')
    except Exception as error:
        print(f'CHECK FAILED: {error}', file=sys.stderr)
        raise SystemExit(1)
