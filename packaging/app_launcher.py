"""Own the local API and its durable worker as one application lifecycle."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser

from release_check import project_root, verify_runtime


def worker_is_ready(value, instance_id):
    """Windows venv redirectors can give Popen a different PID from the worker."""
    if not instance_id or not isinstance(value, dict) or value.get('instance_id') != instance_id:
        return False
    try:
        age = (datetime.utcnow() - datetime.fromisoformat(value.get('heartbeat', ''))).total_seconds()
    except (TypeError, ValueError):
        return False
    return 0 <= age < 15


def stop_worker(worker):
    if worker is None:
        return
    if worker.poll() is None:
        worker.terminate()
    try:
        worker.wait(timeout=10)
    except subprocess.TimeoutExpired:
        worker.kill()
        worker.wait(timeout=5)


def backup_before_upgrade(engine):
    from sqlalchemy import inspect, text
    from app.db.migrations import MIGRATIONS, _backup_existing_sqlite
    if engine.dialect.name != 'sqlite' or 'schema_migrations' not in inspect(engine).get_table_names():
        return
    with engine.connect() as connection:
        applied = {row[0] for row in connection.execute(text('SELECT version FROM schema_migrations'))}
    if any(version not in applied for version, _ in MIGRATIONS):
        path = _backup_existing_sqlite(engine)
        if path:
            print(f'Database backup before upgrade: {path}', flush=True)


def main() -> int:
    root = project_root()
    os.chdir(root)
    sys.path.insert(0, str(root))
    worker = None
    listener = None
    server = None
    monitor = None
    stopping = threading.Event()
    worker_failed = threading.Event()
    original_handlers = {}

    def request_stop(signum, frame):
        stopping.set()
        if server is not None:
            server.should_exit = True
        if worker is not None and worker.poll() is None:
            try:
                worker.terminate()
            except OSError:
                pass

    try:
        verify_runtime(root)
        import uvicorn
        port = int(os.environ.get('STORY_AUTOGEN_PORT', '8000'))
        if not 1 <= port <= 65535:
            raise ValueError('STORY_AUTOGEN_PORT must be between 1 and 65535')
        # Reserve before imports/migrations/worker startup; never start a second app on this port.
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        option = socket.SO_EXCLUSIVEADDRUSE if os.name == 'nt' else socket.SO_REUSEADDR
        listener.setsockopt(socket.SOL_SOCKET, option, 1)
        try:
            listener.bind(('127.0.0.1', port))
        except OSError as error:
            raise RuntimeError(f'Cannot open port {port}. Close the other app using it and retry.') from error
        listener.listen(128)
        for sig in (signal.SIGINT, signal.SIGTERM):
            original_handlers[sig] = signal.signal(sig, request_stop)
        from app.db.session import engine, SessionLocal
        from app.db.models import AppSetting
        from studio_worker.worker import worker_lock
        database = engine.url.database or 'var/story_autogen.db'
        # Refuse an existing worker using the same DB, even if another API port was chosen.
        with worker_lock(str(Path(database).with_suffix('.studio-worker-lock.db'))):
            backup_before_upgrade(engine)
            from app.api.main import app
        if stopping.is_set():
            return 0

        class ManagedServer(uvicorn.Server):
            @contextmanager
            def capture_signals(self):
                # Launcher owns signals. Uvicorn's replay can otherwise exit before child cleanup.
                yield

            def install_signal_handlers(self):
                # Compatibility with Uvicorn versions using the older hook.
                pass

        server = ManagedServer(uvicorn.Config(app, host='127.0.0.1', port=port, reload=False, timeout_graceful_shutdown=10))
        options = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}
        instance_id = str(uuid.uuid4())
        worker_environment = os.environ.copy()
        worker_environment['STORY_AUTOGEN_WORKER_INSTANCE_ID'] = instance_id
        worker = subprocess.Popen([sys.executable, '-m', 'studio_worker.worker'], cwd=root, env=worker_environment, **options)
        url = f'http://127.0.0.1:{port}'
        print(f'Story Autogen: {url}\nData folder: {root / "var"}\nPress Ctrl+C to stop both the app and Studio worker.', flush=True)

        def monitor_runtime():
            ready = False
            deadline = time.monotonic() + 60
            while not stopping.wait(.25):
                if worker.poll() is not None:
                    print(f'Studio worker exited (code {worker.returncode}). Stopping the app; see the error above.', file=sys.stderr, flush=True)
                    worker_failed.set()
                    server.should_exit = True
                    return
                if not ready and server.started:
                    try:
                        with SessionLocal() as db:
                            row = db.get(AppSetting, 'studio_worker')
                            value = row.value if row else {}
                            ready = worker_is_ready(value, instance_id)
                    except Exception:
                        ready = False
                    if ready:
                        print(f'API and Studio worker ready (PID {value.get("pid")}).', flush=True)
                        if os.environ.get('STORY_AUTOGEN_NO_BROWSER') != '1':
                            try:
                                webbrowser.open(url)
                            except Exception as error:
                                print(f'Open {url} in your browser. Browser launch failed: {type(error).__name__}', flush=True)
                if not ready and time.monotonic() > deadline:
                    print('Studio worker did not become ready within 60 seconds. Restart after checking the errors.', file=sys.stderr, flush=True)
                    worker_failed.set()
                    server.should_exit = True
                    return

        monitor = threading.Thread(target=monitor_runtime, daemon=True)
        monitor.start()
        if not stopping.is_set():
            server.run(sockets=[listener])
        return 1 if worker_failed.is_set() or not server.started and not stopping.is_set() else 0
    except KeyboardInterrupt:
        return 0
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        stopping.set()
        stop_worker(worker)
        if listener:
            listener.close()
        if monitor:
            monitor.join(timeout=2)
        for sig, handler in original_handlers.items():
            signal.signal(sig, handler)
        if worker is not None:
            print('API and Studio worker stopped.', flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
