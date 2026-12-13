"""Readiness must identify the worker behind a Windows venv redirector."""
from datetime import datetime, timedelta
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import AppSetting
from app.db.session import Base
from studio_worker import worker


@pytest.fixture
def launcher(monkeypatch):
    folder = Path(__file__).resolve().parents[2] / 'packaging'
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location('release_launcher', folder / 'app_launcher.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_readiness_accepts_instance_even_when_windows_pid_differs(launcher):
    value = {'instance_id': 'current-launch', 'pid': 222,
             'heartbeat': datetime.utcnow().isoformat()}
    assert launcher.worker_is_ready(value, 'current-launch')


@pytest.mark.parametrize('changes', [
    {'instance_id': 'previous-launch'}, {'instance_id': None},
    {'heartbeat': timedelta(seconds=-30)},
    {'heartbeat': timedelta(seconds=30)},
    {'heartbeat': 'invalid'},
])
def test_readiness_rejects_wrong_instance_or_invalid_heartbeat(launcher, changes):
    changes = dict(changes)
    if isinstance(changes.get('heartbeat'), timedelta):
        changes['heartbeat'] = (datetime.utcnow() + changes['heartbeat']).isoformat()
    value = {'instance_id': 'current-launch', 'pid': 222,
             'heartbeat': datetime.utcnow().isoformat(), **changes}
    assert not launcher.worker_is_ready(value, 'current-launch')


def test_both_heartbeat_writers_preserve_launch_identity(tmp_path, monkeypatch):
    engine = create_engine(f'sqlite:///{tmp_path}/heartbeat.db')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(worker, 'SessionLocal', factory)
    monkeypatch.setenv('STORY_AUTOGEN_WORKER_INSTANCE_ID', 'current-launch')

    class EndLoop(Exception):
        pass

    def end_loop(_):
        raise EndLoop

    monkeypatch.setattr(worker.time, 'sleep', end_loop)
    with pytest.raises(EndLoop):
        worker.heartbeat_loop()
    with factory() as db:
        assert db.get(AppSetting, 'studio_worker').value.get('instance_id') == 'current-launch'
    worker.tick()
    with factory() as db:
        assert db.get(AppSetting, 'studio_worker').value.get('instance_id') == 'current-launch'
    monkeypatch.delenv('STORY_AUTOGEN_WORKER_INSTANCE_ID')
    worker.tick()
    with factory() as db:
        value = db.get(AppSetting, 'studio_worker').value
        assert value.get('pid') and value.get('heartbeat')
        assert not value.get('instance_id')
    engine.dispose()
