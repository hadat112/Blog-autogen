"""Lossless local archive for old published draft bodies; never discards the final story."""
import base64
import hashlib
import json
import zlib

from sqlalchemy.orm.attributes import set_committed_value
from app.db.models import WorkflowRecovery


def pack_content(value):
    raw = json.dumps(value, ensure_ascii=False).encode('utf-8')
    archive = {'codec': 'zlib+base64', 'sha256': hashlib.sha256(raw).hexdigest(),
               'data': base64.b64encode(zlib.compress(raw)).decode('ascii')}
    if unpack_content(archive) != value:
        raise ValueError('Draft archive verification failed')
    return archive


def unpack_content(archive):
    if archive.get('codec') != 'zlib+base64':
        raise ValueError('Unsupported draft archive format')
    raw = zlib.decompress(base64.b64decode(archive['data'], validate=True))
    if hashlib.sha256(raw).hexdigest() != archive['sha256']:
        raise ValueError('Draft archive checksum mismatch')
    return json.loads(raw)


def hydrate_content(db, draft):
    if draft is None or draft.content:
        return draft
    recovery = db.get(WorkflowRecovery, draft.id)
    archive = (recovery.artifacts or {}).get('final_content_archive') if recovery else None
    if archive:
        value = unpack_content(archive)
        # API reads expose the original story without writing the expanded body
        # back into SQLite when some other field is committed in this session.
        set_committed_value(draft, 'content', value['content'])
        set_committed_value(draft, 'caption', value['caption'])
    return draft
