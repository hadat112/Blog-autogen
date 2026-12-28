"""Build clean Mac/Windows ZIPs from the same source version and locked dependencies."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def run(command):
    environment = os.environ.copy()
    if not sys.stdin.isatty():
        environment.setdefault('CI', 'true')
    subprocess.run(command, cwd=ROOT, check=True, env=environment)


def ignore_private(directory, names):
    excluded = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '.DS_Store',
        '.env*', 'credentials*.json', 'config.yaml', '*.db', '*.db-*', '*.log')
    return set(excluded(directory, names)) | {name for name in names if (Path(directory) / name).is_symlink()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=('mac', 'windows', 'all'), default='all')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'release')
    parser.add_argument('--data-db', type=Path, help='Explicit private transfer: include this SQLite snapshot in var/')
    parser.add_argument('--config', type=Path, help='Explicit private transfer: include this local config.yaml')
    parser.add_argument('--checkpoint-db', type=Path, help='Optional Studio checkpoint snapshot for a private transfer')
    args = parser.parse_args()
    if (args.config or args.checkpoint_db) and not args.data_db:
        raise RuntimeError('Private config/checkpoint requires an explicit --data-db')
    for path in (args.data_db, args.config, args.checkpoint_db):
        if path and not path.is_file():
            raise RuntimeError(f'Private transfer input is missing: {path}')
    if sys.version_info[:2] != (3, 11):
        raise RuntimeError('Build using Python 3.11.x')
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']
    version = project['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise RuntimeError('pyproject.toml needs a numeric MAJOR.MINOR.PATCH version')
    if json.loads((ROOT / 'frontend/package.json').read_text())['version'] != version:
        raise RuntimeError('Frontend and Python project versions must match before packaging')
    lock = tomllib.loads((ROOT / 'uv.lock').read_text())
    if not any(p['name'] == project['name'] and p['version'] == version for p in lock['package']):
        raise RuntimeError('uv.lock project version does not match pyproject.toml')
    targets = ('mac', 'windows') if args.platform == 'all' else (args.platform,)
    output = args.output_dir.expanduser().resolve()
    names = {target: f'StoryAutogen-{"Mac" if target == "mac" else "Windows"}-v{version}' for target in targets}
    for name in names.values():
        if (output / name).exists() or (output / (name + '.zip')).exists():
            raise RuntimeError(f'{name} already exists. Use another output folder or update the project version; existing releases are never overwritten.')
    for command in ('node', 'pnpm', 'uv'):
        if not shutil.which(command):
            raise RuntimeError(f'Build machine needs {command} in PATH')
    node = subprocess.check_output(['node', '--version'], text=True).strip()
    major, minor, *_ = [int(part) for part in node.lstrip('v').split('.')]
    if not (major > 22 or major == 22 and minor >= 12 or major == 20 and minor >= 19):
        raise RuntimeError('Vite requires Node 20.19+ or 22.12+. Node 24 is recommended; use nvm use.')
    print(f'Building version {version} for {", ".join(targets)} with {node}.', flush=True)
    run(['pnpm', '--dir', 'frontend', 'install', '--frozen-lockfile'])
    run(['pnpm', '--dir', 'frontend', 'build'])
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True))
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = None, None
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.story-build-', dir=output) as temporary:
        staging = Path(temporary)
        requirements = staging / 'requirements-release.txt'
        run(['uv', 'export', '--frozen', '--no-dev', '--no-default-groups', '--no-emit-project',
             '--no-hashes', '--format', 'requirements.txt', '--output-file', str(requirements)])
        archives = []
        for target, name in names.items():
            folder = staging / name
            folder.mkdir()
            for directory in ('app', 'studio_worker', 'mcp_server', 'config'):
                shutil.copytree(ROOT / directory, folder / directory, ignore=ignore_private)
            shutil.copytree(ROOT / 'frontend/dist', folder / 'frontend/dist', ignore=ignore_private)
            for filename in ('README.md', 'prompts.txt', 'pyproject.toml', '.python-version'):
                shutil.copy2(ROOT / filename, folder / filename)
            for filename in ('app_launcher.py', 'release_check.py', 'TRANSFER_DATA.txt'):
                shutil.copy2(ROOT / 'packaging' / filename, folder / filename)
            shutil.copy2(requirements, folder / requirements.name)
            platform_dir = ROOT / 'packaging' / target
            files = ('README_MAC.txt', 'install_mac.command', 'run_mac.command') if target == 'mac' else ('README_WINDOWS.txt', 'install_windows.bat', 'run.bat', 'bootstrap_python.ps1')
            for filename in files:
                destination = folder / filename
                shutil.copy2(platform_dir / filename, destination)
                if destination.suffix == '.command':
                    destination.chmod(0o755)
            if args.data_db:
                from migrate_release_data import assert_idle, offline_database
                (folder / 'var').mkdir()
                for source, filename in ((args.data_db, 'story_autogen.db'), (args.checkpoint_db, 'studio-checkpoints.db')):
                    if source:
                        with offline_database(source) as src:
                            if filename == 'story_autogen.db':
                                assert_idle(src)
                            with sqlite3.connect(folder / 'var' / filename) as dst:
                                src.backup(dst)
                if args.config:
                    shutil.copy2(args.config, folder / 'config.yaml')
                (folder / 'PRIVATE_DATA.txt').write_text('PRIVATE TRANSFER: contains your story DB, account credentials and API keys. Do not distribute publicly. Extract into a new folder; the installer preserves existing data.\n')
            manifest = {'version': version, 'platform': target, 'python': '3.11.x',
                'built_at': datetime.now(timezone.utc).isoformat(), 'source_commit': commit,
                'source_dirty': dirty, 'data_included': bool(args.data_db),
                'files': {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in sorted(folder.rglob('*')) if path.is_file()}}
            (folder / 'release-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
            archive = staging / (name + '.zip')
            with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
                for path in sorted(folder.rglob('*')):
                    if path.is_file():
                        bundle.write(path, str(Path(name) / path.relative_to(folder)))
            archives.append((archive, output / archive.name))
        # All requested archives are complete before exposing either release.
        for archive, destination in archives:
            os.replace(archive, destination)
            print(f'Release ready: {destination}', flush=True)
    print('Version unchanged. Private transfer DB/config included.' if args.data_db else 'Version unchanged. No runtime data or credentials included.', flush=True)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f'BUILD FAILED: {error}', file=sys.stderr)
        raise SystemExit(1)
