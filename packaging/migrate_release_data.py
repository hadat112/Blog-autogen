"""Offline migration: incoming business DB + retained Studio data/index, no model calls."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

STUDIO_TABLES = ('studio_runs', 'studio_revisions', 'studio_indexes', 'studio_attempts',
                 'studio_audit', 'studio_translations', 'studio_deliveries')
ACTIVE = ('queued', 'running', 'translating', 'publishing', 'cancelling')


def read_db(path):
    connection = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def offline_database(path):
    lock = sqlite3.connect(str(path.resolve().with_suffix('.studio-worker-lock.db')), timeout=0)
    try:
        try:
            lock.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError as error:
            raise RuntimeError('Stop the Studio worker before taking a transfer snapshot') from error
        connection = read_db(path)
        try:
            yield connection
        finally:
            connection.close()
    finally:
        lock.close()


def assert_idle(connection):
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in ('jobs', 'studio_runs', 'studio_translations', 'studio_deliveries', 'studio_indexes'):
        if table in tables:
            slots = ','.join('?' for _ in ACTIVE)
            if connection.execute(f'SELECT 1 FROM {table} WHERE status IN ({slots}) LIMIT 1', ACTIVE).fetchone():
                raise RuntimeError(f'{table} has active work. Stop/finish it before creating a transfer snapshot.')
    if 'studio_deliveries' in tables and connection.execute(
        "SELECT 1 FROM studio_deliveries WHERE auto_publish=1 AND status IN ('ready','waiting_translation') LIMIT 1"
    ).fetchone():
        raise RuntimeError('Queued automatic publication must finish or be cancelled before transfer')


def insert_missing(destination, table, rows):
    count = 0
    for row in rows:
        values = dict(row)
        keys = list(values)
        primary = 'key' if table == 'app_settings' else 'id'
        existing = destination.execute(f'SELECT * FROM {table} WHERE {primary}=?', (values[primary],)).fetchone()
        if existing:
            # Incoming business records win. Studio records must never be silently dropped.
            if table.startswith('studio_') and dict(existing) != values:
                raise RuntimeError(f'Conflicting {table} record {values[primary]}')
            continue
        destination.execute(f'INSERT INTO {table} ({",".join(keys)}) VALUES ({",".join("?" for _ in keys)})',
                            [values[key] for key in keys])
        count += 1
    return count


def migrate(incoming, studio, output):
    from sqlalchemy import create_engine
    from app.db.models import Base
    from app.db.migrations import run_migrations
    if output.exists():
        raise RuntimeError('Output already exists; choose a new filename. Originals are never overwritten.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with offline_database(incoming) as primary, offline_database(studio) as secondary:
        assert_idle(primary)
        assert_idle(secondary)
        with sqlite3.connect(output) as copy:
            primary.backup(copy)
        engine = create_engine('sqlite:///' + str(output.resolve()))
        try:
            run_migrations(engine, Base.metadata)
        finally:
            engine.dispose()
        destination = sqlite3.connect(output)
        destination.row_factory = sqlite3.Row
        try:
            counts = {}
            counts['accounts_added'] = insert_missing(destination, 'accounts', secondary.execute('SELECT * FROM accounts'))
            counts['pipelines_added'] = insert_missing(destination, 'pipelines', secondary.execute('SELECT * FROM pipelines'))
            counts['studio_publication_copies_added'] = insert_missing(destination, 'content_drafts',
                secondary.execute("SELECT * FROM content_drafts WHERE kind='studio'"))
            for table in STUDIO_TABLES:
                counts[table] = insert_missing(destination, table, secondary.execute(f'SELECT * FROM {table}'))
            settings = [row for row in secondary.execute('SELECT * FROM app_settings')
                        if row['key'].startswith('studio_') and row['key'] != 'studio_worker']
            insert_missing(destination, 'app_settings', settings)
            # Match by content as well as IDs before accepting any transferred vector.
            hashes = {}
            for article in destination.execute('SELECT id,source_content,original_title FROM articles'):
                text = (article['source_content'] or article['original_title'] or '').strip()
                hashes.setdefault(hashlib.sha256(text.encode()).hexdigest(), article['id'])
            indexed = set()
            for index in destination.execute('SELECT id,entries,source_entries FROM studio_indexes').fetchall():
                evidence = json.loads(index['source_entries'])
                mapping = {}
                for source in evidence:
                    matched = hashes.get(source['hash'])
                    if not matched:
                        raise RuntimeError('Transferred index references source content missing from incoming DB')
                    mapping[source['id']] = matched
                    source['id'] = matched
                    indexed.add(matched)
                entries = json.loads(index['entries'])
                for entry in entries:
                    if 'source_ids' in entry:
                        entry['source_ids'] = [mapping.get(key, key) for key in entry['source_ids']]
                destination.execute('UPDATE studio_indexes SET entries=?,source_entries=? WHERE id=?',
                    (json.dumps(entries, ensure_ascii=False), json.dumps(evidence, ensure_ascii=False), index['id']))
            total = destination.execute('SELECT count(*) FROM articles').fetchone()[0]
            report = {'prepared_at': datetime.now(timezone.utc).isoformat(),
                'incoming_articles': total, 'indexed_sources_retained': len(indexed),
                'additional_sources_kept_unindexed': total - len(indexed), 'new_model_calls': 0,
                'schema_version': destination.execute('SELECT max(version) FROM schema_migrations').fetchone()[0],
                'retained': counts}
            destination.execute('INSERT OR REPLACE INTO app_settings(key,value) VALUES (?,?)',
                                ('release_data_migration', json.dumps(report)))
            destination.commit()
            destination.execute('VACUUM')
            if destination.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Prepared database failed integrity check')
            print(json.dumps(report, ensure_ascii=False, indent=2))
        finally:
            destination.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--incoming-db', type=Path, required=True)
    parser.add_argument('--studio-db', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    migrate(args.incoming_db, args.studio_db, args.output)


if __name__ == '__main__':
    main()
