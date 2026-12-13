from datetime import datetime, timedelta
import sqlite3

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import AppSetting, ContentDraft, Job, StudioIndex, StudioRun, WorkflowRecovery
from app.db.session import Base
from app.services.storage_cleanup_service import CleanupPolicy, StorageCleanup, CleanupConflict


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path}/storage.db')
    with engine.connect() as connection:
        connection.exec_driver_sql('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def seed(db, key, *, state='wordpress_created', status='success', complete=True, days=60):
    old = datetime.utcnow() - timedelta(days=days)
    db.add(ContentDraft(id=key, kind='article_v2', title='Final title', content='FINAL STORY',
                        state=state, wp_post_id='123', wp_url='https://site.test/123', updated_at=old, created_at=old))
    db.add(Job(id=key, draft_id=key, status=status, start_time=old, end_time=old,
               logs=['verbose data'], outputs={'receipt': '123'}))
    db.add(WorkflowRecovery(draft_id=key, active_job_id=key, revision=2, updated_at=old,
        manifest={'model': 'keep'}, artifacts={'complete': complete, 'source': 'large source',
            'assembled': {'content': 'FINAL STORY'}, 'translation:chunk:0': 'translation',
            'wordpress': {'id': '123'}, 'facebook': {'id': 'fb'}, 'unknown': 'keep me'}))
    db.commit()


def policy(**changes):
    return CleanupPolicy(older_than_days=7, keep_newest=1, max_records=100,
                         categories=['workflow_intermediates'], **changes)


def test_preview_is_read_only_for_story_content_and_execute_backs_up(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    service = StorageCleanup(db)
    preview = service.preview(policy())
    assert preview['total_records'] == 1
    entry = preview['items'][0]
    assert entry['record_id'] == 'old'
    assert entry['title'] == 'Final title'
    assert entry['operation'] == 'clear_intermediates'
    assert {'kind': 'translated_chunks', 'count': 1} in entry['changes']
    assert 'original_input' in entry['retained'] and 'final_story' in entry['retained']
    assert 'large source' not in str(entry)
    assert db.get(WorkflowRecovery, 'old').artifacts['source'] == 'large source'
    result = service.execute(preview['token'])
    assert result['total_records'] == 1
    recovery = db.get(WorkflowRecovery, 'old')
    assert recovery.artifacts == {'complete': True, 'source': 'large source', 'wordpress': {'id': '123'},
                                  'facebook': {'id': 'fb'}, 'unknown': 'keep me'}
    assert recovery.revision == 3
    assert db.get(ContentDraft, 'old').content == 'FINAL STORY'
    assert db.get(Job, 'old').outputs == {'receipt': '123'}
    with sqlite3.connect(result['backup_path']) as backup:
        assert 'large source' in backup.execute(
            "select artifacts from workflow_recoveries where draft_id='old'").fetchone()[0]
    with pytest.raises(CleanupConflict):
        service.execute(preview['token'])


@pytest.mark.parametrize('state,status,complete', [
    ('generation_failed', 'failed', False), ('ready_for_review', 'success', True),
    ('wordpress_created', 'cancelled', True), ('wordpress_created', 'running', True),
    ('wordpress_created', 'success', False), ('unknown', 'success', True),
])
def test_unresolved_data_is_protected_regardless_of_age(db, state, status, complete):
    seed(db, 'old', state=state, status=status, complete=complete)
    seed(db, 'new', days=1)
    assert StorageCleanup(db).preview(policy())['total_records'] == 0


def test_missing_receipt_pending_channel_or_failed_sibling_protects_recovery(db):
    for key in ['no-receipt', 'pending', 'failed-sibling']:
        seed(db, key)
    seed(db, 'new', days=1)
    db.get(ContentDraft, 'no-receipt').wp_post_id = None
    db.get(WorkflowRecovery, 'pending').artifacts = {'complete': True, 'source': 'keep', 'telegram_pending': True}
    db.add(Job(id='failed-child', draft_id='failed-sibling', status='failed'))
    db.commit()
    assert StorageCleanup(db).preview(policy())['total_records'] == 0


def test_age_and_newest_count_and_global_batch_limit(db):
    for index in range(5):
        seed(db, str(index), days=60 + index)
    p = CleanupPolicy(older_than_days=7, keep_newest=2, max_records=1,
                      categories=['workflow_intermediates', 'job_logs'])
    preview = StorageCleanup(db).preview(p)
    assert preview['total_records'] == 1
    StorageCleanup(db).execute(preview['token'])
    assert 'source' in db.get(WorkflowRecovery, '0').artifacts
    assert 'source' in db.get(WorkflowRecovery, '1').artifacts
    assert 'assembled' not in db.get(WorkflowRecovery, '4').artifacts


def test_changed_or_expired_preview_never_removes_data(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    service = StorageCleanup(db)
    preview = service.preview(policy())
    db.get(Job, 'old').status = 'running'
    db.commit()
    with pytest.raises(CleanupConflict):
        service.execute(preview['token'])
    assert 'source' in db.get(WorkflowRecovery, 'old').artifacts
    preview = service.preview(policy())
    row = db.get(AppSetting, 'storage_cleanup_preview')
    row.value = {**row.value, 'expires_at': '2000-01-01T00:00:00'}
    db.commit()
    with pytest.raises(CleanupConflict):
        service.execute(preview['token'])


def test_backup_failure_rolls_back_without_consuming_preview(db, monkeypatch):
    seed(db, 'old')
    seed(db, 'new', days=1)
    service = StorageCleanup(db)
    preview = service.preview(policy())
    def fail():
        raise OSError('disk full')
    monkeypatch.setattr(service, '_backup', fail)
    with pytest.raises(OSError):
        service.execute(preview['token'])
    assert 'source' in db.get(WorkflowRecovery, 'old').artifacts
    assert db.get(AppSetting, 'storage_cleanup_preview').value['token'] == preview['token']


def test_job_cleanup_only_clears_verbose_logs_and_retains_history(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    preview = StorageCleanup(db).preview(CleanupPolicy(older_than_days=7, keep_newest=1,
        max_records=100, categories=['job_logs']))
    StorageCleanup(db).execute(preview['token'])
    job = db.get(Job, 'old')
    assert job.logs == []
    assert job.outputs == {'receipt': '123'}
    assert job.draft_id == 'old'
    assert db.get(ContentDraft, 'old').content == 'FINAL STORY'


def test_index_references_and_active_index_are_never_removed(db):
    old = datetime.utcnow() - timedelta(days=60)
    for key in ['active', 'referenced', 'unused', 'newest']:
        db.add(StudioIndex(id=key, status='completed', settings={},
            entries=[{'vector': [1, 0]}], created_at=old + timedelta(days=1 if key == 'newest' else 0)))
    db.add(AppSetting(key='studio_active_index', value={'id': 'active'}))
    db.add(StudioRun(id='run', request_id='request', payload={}, index_version='referenced'))
    db.commit()
    preview = StorageCleanup(db).preview(CleanupPolicy(older_than_days=7, keep_newest=1,
        categories=['unused_indexes']))
    assert preview['total_records'] == 1
    StorageCleanup(db).execute(preview['token'])
    assert db.get(StudioIndex, 'unused') is None
    assert db.get(StudioIndex, 'active') and db.get(StudioIndex, 'referenced')


def test_legacy_job_receipts_and_manual_original_source_survive(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    recovery = db.get(WorkflowRecovery, 'old')
    recovery.manifest = {'source_kind': 'manual'}
    db.add(Job(id='legacy', status='success', start_time=datetime.utcnow() - timedelta(days=100),
        end_time=datetime.utcnow() - timedelta(days=100), logs=[{'detail': 'WP Success: https://site.test/original'}]))
    db.commit()
    preview = StorageCleanup(db).preview(CleanupPolicy(older_than_days=7, keep_newest=1,
        categories=['workflow_intermediates', 'job_logs']))
    StorageCleanup(db).execute(preview['token'])
    assert db.get(WorkflowRecovery, 'old').artifacts['source'] == 'large source'
    assert db.get(Job, 'legacy').logs == [{'detail': 'WP Success: https://site.test/original'}]


def test_nested_unknown_index_references_are_protected(db):
    old = datetime.utcnow() - timedelta(days=60)
    for key in ['active', 'dependency', 'other']:
        db.add(StudioIndex(id=key, status='completed', settings={}, entries=[{'vector': [1]}], created_at=old))
    db.add(AppSetting(key='studio_active_index', value={'id': 'active'}))
    db.add(AppSetting(key='future_feature', value={'nested': {'index_version': 'dependency'}}))
    db.commit()
    preview = StorageCleanup(db).preview(CleanupPolicy(older_than_days=7, keep_newest=1,
        categories=['unused_indexes']))
    assert preview['total_records'] == 0


def test_count_retention_compacts_losslessly_and_old_stories_stay_readable(db):
    from app.services.content_draft_service import ContentDraftService
    from sqlalchemy import text
    seed(db, 'old')
    seed(db, 'new', days=1)
    content = 'Truyện tiếng Việt vẫn phải đọc được. ' * 300
    db.get(ContentDraft, 'old').content = content
    db.get(ContentDraft, 'old').caption = 'Giữ nguyên caption'
    # onupdate changes age, so explicitly retain the old finalization time.
    db.get(ContentDraft, 'old').updated_at = datetime.utcnow() - timedelta(days=60)
    db.commit()
    service = StorageCleanup(db)
    preview = service.preview(CleanupPolicy(older_than_days=7, max_full_successful_drafts=1,
        categories=['published_draft_bodies']))
    assert preview['total_records'] == 1
    service.execute(preview['token'])
    assert db.scalar(text("select content from content_drafts where id='old'")) == ''
    restored = ContentDraftService(db).get('old')
    assert restored.content == content and restored.caption == 'Giữ nguyên caption'
    db.commit()
    assert db.scalar(text("select content from content_drafts where id='old'")) == ''
    assert ContentDraftService(db).list_page()['items']
    assert db.get(WorkflowRecovery, 'old').artifacts['source'] == 'large source'


def test_automatic_count_retention_uses_config_and_preserves_failed_jobs(db):
    from app.services.job_retention_service import JobRetentionService
    now = datetime.utcnow()
    for index in range(5):
        db.add(Job(id=f'job-{index}', status='success', start_time=now - timedelta(days=60 + index)))
    db.add(Job(id='failed', status='failed', input_text='original source', start_time=now - timedelta(days=100)))
    db.commit()
    StorageCleanup(db).save_policy(CleanupPolicy(older_than_days=7, max_stored_jobs=2,
        automatic_retention=True))
    assert JobRetentionService(db).prune() == 3
    db.expire_all()
    assert db.get(Job, 'job-0') and db.get(Job, 'job-1') and db.get(Job, 'failed')
    assert db.get(Job, 'job-4') is None
    last = StorageCleanup(db).info()['last_cleanup']
    assert last['automatic'] is True
    with sqlite3.connect(last['backup_path']) as backup:
        assert backup.execute('select count(*) from jobs').fetchone()[0] == 6


def test_newer_active_job_and_index_dependencies_block_cleanup(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    db.add(Job(id='active', draft_id='old', status='queued'))
    db.commit()
    assert StorageCleanup(db).preview(policy())['total_records'] == 0


def test_commit_failure_rolls_back_every_cleanup_change(db, monkeypatch):
    seed(db, 'old')
    seed(db, 'new', days=1)
    service = StorageCleanup(db)
    preview = service.preview(policy())
    original = service.put
    def fail_after_mutation(key, value):
        if key == 'storage_cleanup_last':
            raise RuntimeError('simulated failure after mutation')
        return original(key, value)
    monkeypatch.setattr(service, 'put', fail_after_mutation)
    with pytest.raises(RuntimeError):
        service.execute(preview['token'])
    assert 'assembled' in db.get(WorkflowRecovery, 'old').artifacts
    assert db.get(AppSetting, 'storage_cleanup_preview').value['token'] == preview['token']


@pytest.mark.parametrize('categories', [
    ['published_draft_bodies', 'workflow_intermediates'],
    ['workflow_intermediates', 'published_draft_bodies'],
])
def test_combining_body_compaction_and_intermediate_cleanup_never_loses_archive(db, categories):
    from app.services.content_draft_service import ContentDraftService
    seed(db, 'old')
    seed(db, 'new', days=1)
    body = 'Final story with enough repeated text to compress safely. ' * 200
    db.get(ContentDraft, 'old').content = body
    db.get(ContentDraft, 'old').updated_at = datetime.utcnow() - timedelta(days=60)
    db.commit()
    service = StorageCleanup(db)
    preview = service.preview(CleanupPolicy(older_than_days=7, keep_newest=1,
        max_full_successful_drafts=1, categories=categories))
    assert preview['total_records'] == 2
    service.execute(preview['token'])
    assert 'final_content_archive' in db.get(WorkflowRecovery, 'old').artifacts
    assert ContentDraftService(db).get('old').content == body


def test_archived_body_remains_in_image_upload_response(db, tmp_path, monkeypatch):
    import asyncio
    from app.api.routes import content_drafts
    from app.services.draft_content_archive import pack_content
    seed(db, 'old')
    final = {'content': 'This final story remains readable.', 'caption': 'Original caption'}
    draft = db.get(ContentDraft, 'old')
    draft.content, draft.caption = '', None
    recovery = db.get(WorkflowRecovery, 'old')
    recovery.artifacts = {**recovery.artifacts, 'final_content_archive': pack_content(final)}
    db.commit()
    target = tmp_path / 'image.png'
    target.write_bytes(b'fake image')
    async def store(_):
        return target
    monkeypatch.setattr(content_drafts, 'store_draft_image', store)
    response = asyncio.run(content_drafts.upload_draft_image('old', image=None, db=db))
    assert response.content == final['content'] and response.caption == final['caption']


def test_invalid_maintenance_preferences_cannot_fail_successful_workflow(db):
    from app.services.job_retention_service import JobRetentionService
    db.add(AppSetting(key='storage_cleanup_policy', value={'keep_newest': -1}))
    db.commit()
    assert JobRetentionService(db).prune() == 0


def test_preview_identity_changes_require_review_again(db):
    from sqlalchemy import text
    seed(db, 'old')
    seed(db, 'new', days=1)
    service = StorageCleanup(db)
    preview = service.preview(policy())
    db.execute(text("update content_drafts set title='A different displayed title' where id='old'"))
    db.commit()
    with pytest.raises(CleanupConflict):
        service.execute(preview['token'])
    assert 'assembled' in db.get(WorkflowRecovery, 'old').artifacts


def test_body_preview_explicitly_says_compression_not_story_deletion(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    db.get(ContentDraft, 'old').content = 'Original final content. ' * 200
    db.get(ContentDraft, 'old').updated_at = datetime.utcnow() - timedelta(days=60)
    db.commit()
    preview = StorageCleanup(db).preview(CleanupPolicy(older_than_days=7,
        max_full_successful_drafts=1, categories=['published_draft_bodies']))
    assert preview['items'][0]['operation'] == 'compress_body'
    assert 'final_story' in preview['items'][0]['retained']


def test_job_count_limit_never_removes_unique_input_or_output_even_with_a_published_draft(db):
    seed(db, 'old')
    seed(db, 'new', days=1)
    old = datetime.utcnow() - timedelta(days=60)
    db.add(Job(id='unique-output', draft_id='old', status='success', start_time=old, end_time=old,
               outputs={'original_ai_response': 'unique information'}))
    db.add(Job(id='unique-input', draft_id='old', status='success', start_time=old, end_time=old,
               input_text='unique original writing instructions'))
    db.commit()
    preview = StorageCleanup(db).preview(CleanupPolicy(older_than_days=7, max_stored_jobs=1,
        categories=['old_jobs']))
    assert preview['total_records'] == 0


def test_age_only_cleanup_ignores_count_limits_and_executes_exact_preview(db):
    seed(db, 'old', days=2)
    seed(db, 'recent', days=0)
    seed(db, 'failed', days=60, state='generation_failed', status='failed', complete=False)
    service = StorageCleanup(db)
    assert service.preview(CleanupPolicy())['total_records'] == 0
    preview = service.preview_by_age(1)
    assert preview['mode'] == 'age_only'
    assert preview['older_than_days'] == 1
    assert any(item['record_id'] == 'old' and item['operation'] == 'clear_intermediates' for item in preview['items'])
    assert not any(item['record_id'] in {'recent', 'failed'} for item in preview['items'])
    assert 'assembled' in db.get(WorkflowRecovery, 'old').artifacts
    service.execute(preview['token'])
    assert 'assembled' not in db.get(WorkflowRecovery, 'old').artifacts
    assert db.get(ContentDraft, 'old').content == 'FINAL STORY'
    assert 'source' in db.get(WorkflowRecovery, 'old').artifacts
    assert 'assembled' in db.get(WorkflowRecovery, 'failed').artifacts
    assert 'assembled' in db.get(WorkflowRecovery, 'recent').artifacts


def test_age_only_zero_days_still_protects_active_data_and_current_library(db):
    seed(db, 'complete', days=0)
    seed(db, 'running', status='running', days=0)
    db.add(StudioIndex(id='active', status='completed', settings={}, entries=[{'vector': [1]}]))
    db.add(AppSetting(key='studio_active_index', value={'id': 'active'}))
    db.commit()
    preview = StorageCleanup(db).preview_by_age(0)
    assert preview['total_records'] > 0
    assert {item['record_id'] for item in preview['items']} == {'complete'}


def test_age_only_preview_keeps_the_500_operation_batch_limit(db):
    old = datetime.utcnow() - timedelta(days=2)
    db.add_all(Job(id=f'metadata-{index}', status='success', start_time=old, end_time=old) for index in range(501))
    db.commit()
    preview = StorageCleanup(db).preview_by_age(1)
    assert preview['total_records'] == 500
    assert len(preview['items']) == 500
    assert db.query(Job).count() == 501


def test_failed_cleanup_is_opt_in_backed_up_and_requires_explicit_abandonment(db):
    seed(db, 'failed', state='generation_failed', status='failed', complete=False, days=60)
    draft = db.get(ContentDraft, 'failed')
    draft.wp_post_id = draft.wp_url = None
    recovery = db.get(WorkflowRecovery, 'failed')
    recovery.artifacts = {'source': {'content': 'original'}, 'translation:chunk:0': 'saved partial'}
    db.get(Job, 'failed').outputs = {}
    draft.updated_at = datetime.utcnow() - timedelta(days=60)
    db.commit()
    service = StorageCleanup(db)
    assert service.preview_by_age(1)['total_records'] == 0
    preview = service.preview_by_age(1, include_failed=True)
    assert preview['requires_failed_confirmation'] is True
    assert preview['items'][0]['operation'] == 'delete_failed_draft'
    assert {'kind': 'failed_draft', 'count': 1} in preview['items'][0]['changes']
    with pytest.raises(CleanupConflict):
        service.execute(preview['token'])
    result = service.execute(preview['token'], confirm_failed_deletion=True)
    assert db.get(ContentDraft, 'failed') is None
    assert db.get(Job, 'failed') is None
    assert db.get(WorkflowRecovery, 'failed') is None
    with sqlite3.connect(result['backup_path']) as backup:
        assert backup.execute("select count(*) from content_drafts where id='failed'").fetchone()[0] == 1


def test_failed_count_retention_only_selects_excess_over_50(db):
    now = datetime.utcnow()
    for index in range(52):
        db.add(ContentDraft(id=f'failed-{index:02}', kind='generated', title='Failed', content='partial',
            state='generation_failed', updated_at=now - timedelta(hours=index + 1), created_at=now - timedelta(hours=index + 1)))
    db.commit()
    preview = StorageCleanup(db).preview(CleanupPolicy(categories=['failed_drafts']))
    assert {item['record_id'] for item in preview['items']} == {'failed-50', 'failed-51'}


@pytest.mark.parametrize('protection', ['running', 'unknown', 'receipt', 'pending', 'referenced'])
def test_old_failed_drafts_with_live_or_publication_evidence_are_protected(db, protection):
    seed(db, 'failed', state='generation_failed', status='failed', complete=False, days=60)
    draft = db.get(ContentDraft, 'failed')
    draft.wp_post_id = draft.wp_url = None
    recovery = db.get(WorkflowRecovery, 'failed')
    recovery.artifacts = {'source': 'original'}
    db.get(Job, 'failed').outputs = {}
    if protection == 'running':
        db.get(Job, 'failed').status = 'running'
    elif protection == 'unknown':
        draft.state = 'publish_unknown'
    elif protection == 'receipt':
        recovery.artifacts = {'facebook': {'id': 'posted'}}
    elif protection == 'pending':
        recovery.artifacts = {'wordpress_pending': True}
    else:
        db.add(Job(id='outside', status='failed', parent_job_id='failed'))
    draft.updated_at = datetime.utcnow() - timedelta(days=60)
    db.commit()
    assert StorageCleanup(db).preview_by_age(1, include_failed=True)['total_records'] == 0


def test_failed_bundle_deletion_handles_children_composition_and_rollback(db, monkeypatch):
    from app.db.models import TextStoryComposition
    seed(db, 'failed', state='generation_failed', status='failed', complete=False, days=60)
    draft = db.get(ContentDraft, 'failed')
    draft.wp_post_id = draft.wp_url = None
    draft.updated_at = datetime.utcnow() - timedelta(days=60)
    db.get(WorkflowRecovery, 'failed').artifacts = {'source': 'manual input'}
    db.get(Job, 'failed').outputs = {}
    old = datetime.utcnow() - timedelta(days=60)
    db.add(Job(id='child', draft_id='failed', status='failed', parent_job_id='failed', start_time=old, end_time=old))
    db.add(TextStoryComposition(id='composition', draft_id='failed', source_text='original',
        prompt_version='v1', updated_at=old))
    db.commit()
    service = StorageCleanup(db)
    preview = service.preview_by_age(1, include_failed=True)
    original_put = service.put
    def fail(key, value):
        if key == 'storage_cleanup_last':
            raise RuntimeError('transaction aborted')
        original_put(key, value)
    monkeypatch.setattr(service, 'put', fail)
    with pytest.raises(RuntimeError):
        service.execute(preview['token'], confirm_failed_deletion=True)
    assert db.get(ContentDraft, 'failed') and db.get(Job, 'child') and db.get(TextStoryComposition, 'composition')
    monkeypatch.setattr(service, 'put', original_put)
    service.execute(preview['token'], confirm_failed_deletion=True)
    assert db.get(ContentDraft, 'failed') is None
    assert db.get(Job, 'child') is None
    assert db.get(TextStoryComposition, 'composition') is None


@pytest.mark.parametrize('receipt', [
    {'fb_post_id': 'posted'}, {'tg_status': 'sent'}, {'facebook_post_id': 'posted'},
    {'fb_comment_id': 'comment'}, {'telegram_message_id': 'sent'},
])
def test_failed_cleanup_retains_persisted_social_publication_receipts(db, receipt):
    seed(db, 'failed', state='generation_failed', status='failed', complete=False, days=60)
    draft = db.get(ContentDraft, 'failed')
    draft.wp_post_id = draft.wp_url = None
    draft.updated_at = datetime.utcnow() - timedelta(days=60)
    db.get(WorkflowRecovery, 'failed').artifacts = {'source': 'original'}
    db.get(Job, 'failed').outputs = receipt
    db.commit()
    assert StorageCleanup(db).preview_by_age(1, include_failed=True)['total_records'] == 0


def test_existing_automatic_policy_does_not_silently_opt_into_new_failure_deletion(db):
    from app.services.job_retention_service import JobRetentionService
    old = datetime.utcnow() - timedelta(days=60)
    db.add_all(ContentDraft(id=f'old-failed-{i}', kind='generated', state='generation_failed',
        title='Failed', content='partial', created_at=old, updated_at=old) for i in range(51))
    db.add(AppSetting(key='storage_cleanup_policy', value={'automatic_retention': True}))
    db.commit()
    JobRetentionService(db).prune()
    assert db.query(ContentDraft).count() == 51
    StorageCleanup(db).save_policy(CleanupPolicy(automatic_retention=True, max_failed_drafts=50))
    JobRetentionService(db).prune()
    db.expire_all()
    assert db.query(ContentDraft).count() == 50
