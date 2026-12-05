import asyncio
from app.domain.workflow_runner import WorkflowGroup, WorkflowRunner


def test_two_workflows_start_before_either_finishes():
    async def run():
        runner = WorkflowRunner()
        entered = []
        both = asyncio.Event()
        async def work(name):
            entered.append(name)
            if len(entered) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), timeout=.3)
        runner.start('first', lambda: work('first'))
        runner.start('second', lambda: work('second'))
        await runner.worker_task
        assert entered == ['first', 'second']
    asyncio.run(run())


def test_new_workflow_wakes_dispatcher_while_another_is_running():
    async def run():
        runner = WorkflowRunner()
        first_entered, release, second_entered = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def first():
            first_entered.set()
            await release.wait()
        async def second():
            second_entered.set()
        runner.start('first', first)
        await first_entered.wait()
        runner.start('second', second)
        try:
            await asyncio.wait_for(second_entered.wait(), timeout=.3)
        finally:
            release.set()
            await runner.worker_task
    asyncio.run(run())


def test_cancelling_async_wrappers_does_not_release_real_thread_slots():
    from app.domain.workflow_threads import run_workflow_blocking
    import threading
    async def run():
        release = threading.Event()
        lock = threading.Lock()
        state = {'active':0, 'peak':0}
        def work():
            with lock:
                state['active'] += 1
                state['peak'] = max(state['peak'],state['active'])
            release.wait(timeout=3)
            with lock:
                state['active'] -= 1
        first = [asyncio.create_task(run_workflow_blocking(work)) for _ in range(8)]
        second = []
        try:
            for _ in range(300):
                if state['active'] == 8:
                    break
                await asyncio.sleep(.005)
            assert state['active'] == 8
            for task in first:
                task.cancel()
            await asyncio.gather(*first,return_exceptions=True)
            second = [asyncio.create_task(run_workflow_blocking(work)) for _ in range(8)]
            await asyncio.sleep(.1)
            assert state['peak'] == 8
        finally:
            release.set()
            await asyncio.gather(*second,return_exceptions=True)
    asyncio.run(run())


def test_worker_admission_timeout_does_not_start_network_operation(monkeypatch):
    import threading
    import pytest
    import app.domain.workflow_threads as module
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    release = threading.Timer(.2, slots.release)
    release.start()
    monkeypatch.setattr(module, '_slots', slots)
    entered = []
    async def run():
        with pytest.raises(TimeoutError, match='Workflow worker wait timed out'):
            await module.run_workflow_blocking(lambda: entered.append(True), worker_wait_timeout=.02)
    try:
        asyncio.run(run())
        assert not entered
    finally:
        release.join(1)
    assert slots.acquire(blocking=False)
    slots.release()


def test_failure_before_workflow_starts_marks_job_failed(tmp_path, monkeypatch):
    import app.domain.workflow_runner as module
    from app.db import models
    from app.db.session import Base
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f'sqlite:///{tmp_path / "runner.db"}')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(module, 'SessionLocal', factory)
    with factory() as db:
        db.add(models.Job(id='waiting', workflow_type='article_v1', status='queued', draft_id='draft'))
        db.add(models.ContentDraft(id='draft', kind='article', state='generating'))
        db.commit()
    async def fail():
        raise TimeoutError('Workflow worker wait timed out')
    async def run():
        runner = module.WorkflowRunner()
        runner.start('waiting', fail)
        await runner.worker_task
    asyncio.run(run())
    with factory() as db:
        job = db.get(models.Job, 'waiting')
        assert job.status == 'failed'
        assert 'worker wait timed out' in job.logs[-1]['detail']
        assert db.get(models.ContentDraft, 'draft').state == 'generation_failed'
    engine.dispose()


def test_articles_share_fifo_by_quota_without_blocking_other_work():
    async def run():
        runner = WorkflowRunner()
        release = asyncio.Event()
        other_started = asyncio.Event()
        events = []

        async def article(name):
            events.append(name)
            if name == 'first':
                await release.wait()
                events.append('first finished')

        async def other():
            other_started.set()

        runner.start('first', lambda: article('first'), group=WorkflowGroup('account'))
        for index in range(10):
            name = str(index)
            runner.start(name, lambda name=name: article(name), group=WorkflowGroup('account'))
        runner.start('other', other, group=WorkflowGroup('another account'))
        try:
            await asyncio.wait_for(other_started.wait(), 1)
            assert events == ['first']
        finally:
            release.set()
            await runner.worker_task
        assert events == ['first', 'first finished', *map(str, range(10))]

    asyncio.run(run())


def test_two_sequential_articles_can_progress_independently():
    async def run():
        runner = WorkflowRunner()
        group = WorkflowGroup("account", 2)
        started = [asyncio.Event() for _ in range(3)]
        release = [asyncio.Event() for _ in range(3)]

        async def work(index):
            started[index].set()
            await release[index].wait()

        for index in range(3):
            runner.start(str(index), lambda i=index: work(i), group=group)
        try:
            await asyncio.wait_for(started[1].wait(), 1)
            assert started[0].is_set() and not started[2].is_set()
            release[1].set()
            await asyncio.wait_for(started[2].wait(), 1)
        finally:
            for event in release:
                event.set()
            await runner.worker_task

    asyncio.run(run())


def test_article_limits_and_release_before_publication():
    from app.domain.workflow_runner import finish_article_ai

    async def run():
        runner = WorkflowRunner()
        limits = {'a': 1, 'b': 2, 'c': 4}
        started = {key: [] for key in limits}
        gates = {}
        published = asyncio.Event()

        async def work(key, index):
            started[key].append(index)
            await gates[key, index].wait()
            finish_article_ai()
            if (key, index) == ('b', 1):
                await published.wait()

        for key, limit in limits.items():
            for index in range(limit + 2):
                gates[key, index] = asyncio.Event()
                runner.start(f'{key}{index}', lambda k=key, i=index: work(k, i),
                             group=WorkflowGroup(key, limit))
        try:
            async def check():
                while len(started['c']) < 4:
                    await asyncio.sleep(.001)
                assert started == {'a': [0], 'b': [0, 1], 'c': [0, 1, 2, 3]}
                gates['b', 1].set()
                while len(started['b']) < 3:
                    await asyncio.sleep(.001)
                assert started['b'] == [0, 1, 2]
            await asyncio.wait_for(check(), 2)
        finally:
            published.set()
            for gate in gates.values():
                gate.set()
            await runner.worker_task

    asyncio.run(run())


def test_grouped_cancel_preserves_slot_until_real_worker_returns(monkeypatch):
    import threading
    from app.domain.workflow_threads import run_workflow_blocking

    async def run():
        runner = WorkflowRunner()
        cancelled = []
        monkeypatch.setattr(runner, '_mark_cancelled', cancelled.append)
        entered, release = threading.Event(), threading.Event()
        following = asyncio.Event()

        def network_call():
            entered.set()
            assert release.wait(3)

        async def next_job():
            following.set()

        group = WorkflowGroup('account')
        runner.start('current', lambda: run_workflow_blocking(network_call), group=group)
        runner.start('skip', next_job, group=group)
        runner.start('next', next_job, group=group)
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            await runner.cancel('skip')
            await runner.cancel('current')
            assert cancelled == ['skip', 'current']
            await asyncio.sleep(.02)
            assert not following.is_set()
        finally:
            release.set()
            await runner.worker_task
        assert following.is_set()
    asyncio.run(run())


def test_live_quota_changes_wake_queue_and_preserve_fifo(monkeypatch):
    import importlib
    from app.integrations.ai.scheduler import AIRequestScheduler

    scheduler = AIRequestScheduler()
    module = importlib.import_module('app.domain.workflow_runner')
    monkeypatch.setattr(module, 'ai_request_scheduler', scheduler)

    async def run():
        runner = WorkflowRunner()
        gates = [asyncio.Event() for _ in range(5)]
        started = [asyncio.Event() for _ in gates]
        order = []

        async def work(index):
            order.append(index)
            started[index].set()
            await gates[index].wait()

        scheduler.register('shared', 'one', 1)
        scheduler.register('shared', 'two', 4)
        for index, owner in enumerate(['one', 'two', 'one', 'one', 'two']):
            runner.start(str(index), lambda i=index: work(i),
                         group=WorkflowGroup('shared', 4, owner))
        try:
            await asyncio.wait_for(started[0].wait(), 1)
            assert order == [0]
            scheduler.register('shared', 'one', 2)
            await asyncio.wait_for(started[1].wait(), 1)
            scheduler.register('shared', 'one', 1)
            gates[1].set()
            await asyncio.sleep(.02)
            assert order == [0, 1]
            scheduler.register('new', 'two', 1)
            await asyncio.wait_for(started[4].wait(), 1)
            gates[0].set()
            await asyncio.wait_for(started[2].wait(), 1)
            assert order == [0, 1, 4, 2]
        finally:
            for gate in gates:
                gate.set()
            await runner.worker_task
        assert order[-1] == 3
    asyncio.run(run())
