from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.db.session import Base
from app.db.models import Article, StudioIndex
from studio_worker.indexing import build_index


def test_writer_cards_are_synthesized_across_sources(tmp_path, monkeypatch):
    class Provider:
        def __init__(self, *args): pass
        def generate(self, step, messages):
            if step == "index_synthesis":
                return {"cards": [{"id": "habit", "group": "habit",
                     "technique": "A familiar routine changes", "question": "Why now?",
                     "payoff": "Reveal motive", "source_ids": ["a", "b"]}]}
            return {"group": "family", "technique": "routine", "question": "why", "payoff": "motive",
                    "summary": "A specific plot", "opening_location": "body"}
        def embed(self, texts, model): return [[1., 0.] for _ in texts]
    monkeypatch.setattr("studio_worker.indexing.StudioProvider", Provider)
    engine = create_engine(f"sqlite:///{tmp_path}/db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for id in ["a", "b"]:
            db.add(Article(id=id, source_url=id, original_title=id, source_content=id,
                           theme_tags=[], word_count=1, analysis_status="completed"))
        db.add(StudioIndex(id="index", error="Previous failure", settings={"account_id": "x", "embedding_model": "embed"}))
        db.commit()
        build_index(db, "index")
        cards = db.get(StudioIndex, "index").entries
        assert len(cards) == 1
        assert db.get(StudioIndex, "index").error is None
        assert cards[0]["source_ids"] == ["a", "b"]


def test_retry_retains_one_source_snapshot_when_archive_changes(tmp_path, monkeypatch):
    class Provider:
        analyses = 0
        fail = True
        def __init__(self, *args): pass
        def generate(self, step, messages):
            if step == "index_synthesis":
                return {"cards": [{"id": "habit", "group": "habit", "technique": "A habit changes",
                                  "question": "Why?", "payoff": "Motive", "source_ids": ["a"]}]}
            self.__class__.analyses += 1
            return {"group": "plot", "technique": "habit", "question": "why",
                    "payoff": "motive", "summary": "Original summary", "opening_location": "body"}
        def embed(self, texts, model):
            if self.fail: raise RuntimeError("Temporary embedding outage")
            return [[1., 0.] for _ in texts]
    monkeypatch.setattr("studio_worker.indexing.StudioProvider", Provider)
    engine = create_engine(f"sqlite:///{tmp_path}/retry.db")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Article(id="a", source_url="a", original_title="Title", source_content="Original",
                       theme_tags=[], word_count=1, analysis_status="pending"))
        db.add(StudioIndex(id="idx", settings={"account_id": "x", "embedding_model": "embed"}))
        db.commit()
        import pytest
        with pytest.raises(RuntimeError):
            build_index(db, "idx")
        db.get(Article, "a").source_content = "Updated after the failed build"
        db.commit()
        Provider.fail = False
        build_index(db, "idx")
        assert len(db.get(StudioIndex, "idx").source_entries) == 1
        assert Provider.analyses == 1
