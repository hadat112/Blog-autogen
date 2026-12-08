"""Durable timing and word counts without changing job cancellation state."""
from datetime import datetime, timezone
from sqlalchemy import select, update


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def words(value):
    return len((value or '').split())


def elapsed_ms(start, end):
    return max(0, round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() * 1000))


def write(db, row, change):
    model = type(row)
    progress = dict(db.scalar(select(model.progress).where(model.id == row.id)) or {})
    change(progress)
    db.execute(update(model).where(model.id == row.id).values(progress=progress))
    db.commit()
    return progress


def start_job(db, row, source_words=0):
    def change(value):
        previous = {key: item for key, item in value.items() if key != 'history'}
        history = list(value.get('history', []))
        if previous.get('started_at'):
            history.append(previous)
        value.clear()
        value.update(started_at=timestamp(), finished_at=None, source_words=source_words,
                     output_words=0, steps=[], history=history[-10:])
    return write(db, row, change)


def plan_steps(db, row, steps):
    def change(value):
        existing = {step['id']: step for step in value.get('steps', [])}
        value['steps'] = [existing.get(key) or {'id': key, 'label': label, 'status': 'queued'} for key, label in steps]
    return write(db, row, change)


def start_step(db, row, key, label, input_words=0):
    def change(value):
        steps = [dict(step) for step in value.get('steps', [])]
        step = next((step for step in steps if step['id'] == key), None)
        if step is None:
            step = {'id': key}
            steps.append(step)
        step.update(label=label, status='running', started_at=timestamp(), finished_at=None,
                    input_words=input_words, output_words=0, cached=False)
        value.update(steps=steps, current_step=key)
    return write(db, row, change)


def finish_step(db, row, key, output_words=0, cached=False):
    def change(value):
        steps = [dict(step) for step in value.get('steps', [])]
        step = next(step for step in steps if step['id'] == key)
        end = timestamp()
        step.update(status='done', finished_at=end, duration_ms=elapsed_ms(step['started_at'], end),
                    output_words=output_words, cached=cached)
        value['steps'] = steps
        translated = [step for step in steps if step['id'].startswith('chunk:') and step.get('status') == 'done']
        if translated:
            value['output_words'] = sum(step.get('output_words', 0) for step in translated)
            value['completed_source_words'] = sum(step.get('input_words', 0) for step in translated)
    return write(db, row, change)


def finish_job(db, row, outcome, output_words=None):
    def change(value):
        end = timestamp()
        value.update(finished_at=end)
        if output_words is not None:
            value['output_words'] = output_words
        if value.get('started_at'):
            value['duration_ms'] = elapsed_ms(value['started_at'], end)
        steps = [dict(step) for step in value.get('steps', [])]
        for step in steps:
            if step.get('status') == 'running':
                step.update(status=outcome, finished_at=end, duration_ms=elapsed_ms(step['started_at'], end))
            elif step.get('status') == 'queued' and outcome != 'done':
                step['status'] = 'skipped'
        value['steps'] = steps
    return write(db, row, change)


def ensure_active(db, row, status):
    current = db.scalar(select(type(row).status).where(type(row).id == row.id))
    if current != status:
        raise InterruptedError('Cancellation requested')
