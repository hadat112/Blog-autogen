from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.routes.storage import router
from app.db.session import Base, get_db


def test_storage_policy_validation_preview_and_no_implicit_cleanup(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path}/api.db', connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def sessions():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = sessions
    client = TestClient(app)
    assert client.get('/settings/storage').json()['cleanup_available'] is True
    assert client.put('/settings/storage/policy', json={'older_than_days': 0}).status_code == 422
    assert client.post('/settings/storage/preview', json={'categories': ['drafts']}).status_code == 422
    assert client.post('/settings/storage/preview', json={'categories': []}).status_code == 422
    assert client.put('/settings/storage/policy', json={'keep_newest': 50}).json()['keep_newest'] == 50
    preview = client.post('/settings/storage/preview', json={'keep_newest': 50}).json()
    assert preview['total_records'] == 0
    assert client.post('/settings/storage/cleanup', json={'token': preview['token']}).status_code == 409
    assert client.post('/settings/storage/cleanup', json={'token': 'invented'}).status_code == 409
    assert client.post('/settings/storage/preview-by-age', json={'older_than_days': -1}).status_code == 422
    assert client.post('/settings/storage/preview-by-age', json={'older_than_days': 3651}).status_code == 422
    age_preview = client.post('/settings/storage/preview-by-age', json={'older_than_days': 0})
    assert age_preview.status_code == 200
    assert age_preview.json()['mode'] == 'age_only'
    assert age_preview.json()['items'] == []
    assert client.get('/settings/storage').json()['policy']['keep_newest'] == 50
    assert client.get('/settings/storage').json()['policy']['max_failed_drafts'] == 50
    assert client.put('/settings/storage/policy', json={'max_failed_drafts': 51}).status_code == 422
    engine.dispose()
