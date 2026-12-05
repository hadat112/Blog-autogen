from datetime import datetime
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db.session import Base, get_db
from app.db.models import Account, AppSetting, StudioIndex
from app.api.routes.story_studio import router


def test_web_can_configure_build_and_create(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def session():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    client = TestClient(app)
    with factory() as db:
        db.add(Account(id="ai", name="AI", type="ai", config={}))
        db.commit()
    assert client.put("/api/story-studio/settings", json={"account_id": "ai", "embedding_model": "embed"}).status_code == 200
    build = client.post("/api/story-studio/index-builds", json={"request_id": "build1"})
    assert build.status_code == 202
    with factory() as db:
        index = db.get(StudioIndex, build.json()["id"])
        index.status = "completed"
        db.add(AppSetting(key="studio_active_index", value={"id": index.id}))
        db.add(AppSetting(key="studio_worker", value={"heartbeat": datetime.utcnow().isoformat()}))
        db.commit()
    payload = {"request_id": "r1", "brief": "Two sisters", "language": "English", "target_words": 900}
    response = client.post("/api/story-studio/runs", json=payload)
    assert response.status_code == 202
    assert client.post("/api/story-studio/runs", json=payload).json()["id"] == response.json()["id"]


def test_full_http_workflow_with_worker(tmp_path, monkeypatch):
    from tests.studio.test_runner import FakeProvider
    from studio_worker.worker import tick
    engine = create_engine(f"sqlite:///{tmp_path}/workflow.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("studio_worker.worker.SessionLocal", factory)
    monkeypatch.setattr("studio_worker.runner.StudioProvider", FakeProvider)
    def session():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    client = TestClient(app)
    with factory() as db:
        db.add(StudioIndex(id="idx", status="completed",
            settings={"account_id": "fake", "embedding_model": "test"},
            entries=[{"id": "habit", "technique": "habit changes", "vector": [1, 0]}],
            source_entries=[{"id": "source", "summary": "other", "vector": [1, 0]}]))
        db.add(AppSetting(key="studio_active_index", value={"id": "idx"}))
        db.add(AppSetting(key="studio_worker", value={"heartbeat": datetime.utcnow().isoformat()}))
        db.commit()
    run = client.post("/api/story-studio/runs", json={
        "request_id": "one", "brief": "Two sisters", "language": "English", "target_words": 900,
    }).json()
    assert tick()
    path = "/api/story-studio/runs/" + run["id"]
    detail = client.get(path).json()
    assert detail["status"] == "awaiting_review"
    assert detail["qa_history"][0]["iteration"] == 0
    assert detail["qa_history"][0]["qa"]["status"] == "pass"
    assert detail["revisions"][0]["content"]["story"]
    reviewed = client.post(path + "/reviews", json={
        "request_id": "review", "draft_version": 1, "decision": "approve",
    })
    assert reviewed.json()["status"] == "approved"
    assert not tick()


def test_offline_worker_returns_recoverable_error(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/offline.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def session():
        with factory() as db:
            yield db
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    response = TestClient(app).post("/api/story-studio/runs", json={
        "request_id": "r", "brief": "Family", "language": "English", "target_words": 900,
    })
    assert response.status_code == 503
    assert "worker" in response.json()["detail"].lower()


def test_failed_build_retry_uses_corrected_settings_and_is_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/retry.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    def session():
        with factory() as db:
            yield db
    app = FastAPI(); app.include_router(router)
    app.dependency_overrides[get_db] = session
    with factory() as db:
        db.add(Account(id="ai", name="AI", type="ai", config={}))
        db.add(AppSetting(key="studio_settings", value={"account_id": "ai", "embedding_model": "correct"}))
        db.add(StudioIndex(id="failed", status="failed", settings={"account_id": "ai", "embedding_model": "typo"}))
        db.commit()
    client = TestClient(app)
    assert client.post("/api/story-studio/index-builds", json={"request_id": "failed"}).json()["status"] == "failed"
    path = "/api/story-studio/index-builds/failed/retry"
    assert client.post(path, json={"request_id": "retry1"}).json()["status"] == "queued"
    assert client.post(path, json={"request_id": "retry1"}).json()["status"] == "queued"
    with factory() as db:
        assert db.get(StudioIndex, "failed").settings["embedding_model"] == "correct"
