"""Resumable embedding-only phase; activation is atomic and never rewrites the library."""
import hashlib
import json
from datetime import datetime, timezone
import numpy as np
from sqlalchemy import delete, select
from app.db.models import AppSetting
from app.services.story_studio_store import Conflict, StudioStore
from app.services.studio_index_store import active_id, clean_material, embedding_profile, material_hash
from studio_worker.providers import StudioProvider


def now():
    return datetime.now(timezone.utc).isoformat()


def vector_provider(db, index, run_id):
    config = index.settings
    account_id = config.get('embedding_account_id') or config['account_id']
    profile = config.get('embedding_profile')
    return StudioProvider(db, account_id, run_id,
        profile={'model': config['embedding_model'], 'base_url': profile['base_url']} if profile else None)


def checked_vectors(value, count, dimension):
    array = np.asarray(value, dtype=np.float32)
    if array.ndim != 2 or array.shape[0] != count or array.shape[1] == 0 or not np.isfinite(array).all():
        raise ValueError('Embedding batch has invalid vector count or numeric values')
    if dimension is not None and array.shape[1] != dimension:
        raise ValueError('Embedding dimensions changed between batches')
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms == 0):
        raise ValueError('Embedding batch contains a zero vector')
    return (array / norms).tolist(), array.shape[1]


def embed_material(db, index):
    cards, sources = clean_material(index.entries), clean_material(index.source_entries)
    if not cards or any(not isinstance(item.get('summary'), str) or not item['summary'].strip() for item in sources):
        raise ValueError('Prepared library has missing techniques or source summaries')
    fingerprint = material_hash(cards, sources)
    if index.settings.get('material_fingerprint', fingerprint) != fingerprint:
        raise ValueError('The pinned narrative library changed during embedding')
    provider = vector_provider(db, index, index.id)
    model = index.settings['embedding_model']
    profile = index.settings.get('embedding_profile') or embedding_profile(db,
        index.settings.get('embedding_account_id') or index.settings['account_id'], model)
    index.settings = {**index.settings, 'embedding_profile': profile, 'material_fingerprint': fingerprint}
    total = len(cards) + len(sources)
    previous = index.settings.get('embedding_progress', {})
    progress = {'started_at': previous.get('started_at') or now(), 'finished_at': None,
                'completed_vectors': 0, 'total_vectors': total, 'phase': 'embedding', 'dimension': None}
    index.settings = {**index.settings, 'embedding_progress': progress}
    db.commit()
    prefix = 'studio-index-batch:' + hashlib.sha256(index.id.encode()).hexdigest() + ':'
    outputs = {}
    dimension = None
    completed = 0
    for kind, values in (('techniques', cards), ('sources', sources)):
        output = []
        for offset in range(0, len(values), 32):
            items = values[offset:offset + 32]
            texts = [json.dumps(item, ensure_ascii=False, sort_keys=True) for item in items] if kind == 'techniques' else [item['summary'] for item in items]
            digest = hashlib.sha256(json.dumps({'texts': texts, 'profile': profile}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            key = prefix + kind + ':' + str(offset)
            saved = db.get(AppSetting, key)
            vectors = None
            if saved and saved.value.get('request_hash') == digest:
                try:
                    vectors, candidate_dimension = checked_vectors(saved.value['vectors'], len(items), dimension)
                except (ValueError, KeyError, TypeError):
                    vectors = None
                else:
                    dimension = candidate_dimension
            if vectors is None:
                vectors, dimension = checked_vectors(provider.embed(texts, model), len(items), dimension)
                value = {'request_hash': digest, 'vectors': vectors}
                if saved:
                    saved.value = value
                else:
                    db.add(AppSetting(key=key, value=value))
                db.commit()
            output.extend(vectors)
            completed += len(items)
            progress = {**progress, 'completed_vectors': completed, 'current_group': kind, 'dimension': dimension}
            index.settings = {**index.settings, 'embedding_progress': progress}
            db.commit()
        outputs[kind] = output
    if 'source_index_version' in index.settings and index.settings['source_index_version'] != active_id(db):
        raise Conflict('The active library changed before completion. The previous index was kept.')
    index.entries = [{**item, 'vector': vector} for item, vector in zip(cards, outputs['techniques'])]
    index.source_entries = [{**item, 'vector': vector} for item, vector in zip(sources, outputs['sources'])]
    index.status, index.error = 'completed', None
    index.settings = {**index.settings, 'coverage': {'techniques': len(cards), 'sources': len(sources)},
        'embedding_progress': {**progress, 'phase': 'completed', 'finished_at': now()}}
    active = db.get(AppSetting, 'studio_active_index')
    if active:
        active.value = {'id': index.id}
    else:
        db.add(AppSetting(key='studio_active_index', value={'id': index.id}))
    StudioStore(db)._audit(index.id, 'index-active:' + index.id, 'index_activated', {
        'index_version': index.id, 'mode': index.settings.get('operation', 'rebuild'),
        'source_count': len(sources), 'technique_count': len(cards), 'embedding_model': model,
        'embedding_account_id': profile['account_id'], 'dimension': dimension})
    db.execute(delete(AppSetting).where(AppSetting.key.startswith(prefix)))
    db.commit()
