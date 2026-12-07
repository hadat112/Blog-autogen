"""Bind graph nodes to versioned database artifacts."""
import sqlite3
from pathlib import Path
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlalchemy import select
from app.db.models import StudioIndex, StudioAudit, AppSetting
from app.services.story_studio_store import StudioStore, PROMPT_VERSION, RUBRIC_VERSION
from studio_worker.providers import StudioProvider
from studio_worker.retrieval import rank_entries
from studio_worker.graph import create_graph, create_opening_graph
from studio_worker.prompts import build_messages, build_opening_review
from studio_worker.outputs import validate_outline, compose_draft, opening_view, validate_opening_qa, apply_opening_repair


TITLE_GUIDANCE = (
    "Create a distinctive Facebook narrative headline in the requested language. "
    "Anchor it in a specific relationship or character and a concrete unexpected event from this story. "
    "Open a clear curiosity gap while preserving the ending's surprise. "
    "Consider three distinct candidates internally and return the strongest as title. "
    "Use one or two short, natural sentences with a truthful promise the story fulfills."
)


def run_story(db, run_id):
    store = StudioStore(db)
    run = store.get_run(run_id)
    if run.status in {"awaiting_review", "approved", "publishing", "published", "wordpress_created", "publish_unknown", "publish_failed"}:
        return
    run.artifacts = {**(run.artifacts or {}), "_versions": {"prompt": PROMPT_VERSION, "rubric": RUBRIC_VERSION}}
    db.commit()
    index = db.get(StudioIndex, run.index_version)
    settings_row = db.get(AppSetting, "studio_settings")
    current_settings = settings_row.value if settings_row else {}
    writing_account_id = current_settings.get("account_id") or index.settings["account_id"]
    embedding_account_id = index.settings.get("embedding_account_id") or index.settings["account_id"]
    provider = StudioProvider(db, writing_account_id, run.id)
    embedding_provider = provider if writing_account_id == embedding_account_id else StudioProvider(db, embedding_account_id, run.id)
    model = index.settings["embedding_model"]
    revision = run.draft_version
    writing_brief = {key: run.payload[key] for key in ("brief", "language", "target_words") if key in run.payload}
    note = ""
    previous_draft = store.revisions(run.id)[-1].content if revision else None
    if revision:
        last_review = db.scalars(select(StudioAudit).where(
            StudioAudit.run_id == run.id, StudioAudit.event == "reviewed"
        ).order_by(StudioAudit.created_at.desc())).first()
        note = last_review.data.get("note", "") if last_review else ""
    def cached(name, action):
        def node(state):
            key = f"{revision}:{name}:{state.get('repairs', 0)}"
            db.refresh(run)
            saved = (run.artifacts or {}).get(key)
            if saved is not None:
                return saved
            run.step = name
            db.commit()
            with trace.get_tracer(__name__).start_as_current_span(
                name, record_exception=False, set_status_on_exception=False
            ) as span:
                span.set_attribute("studio.run_id", run.id)
                try:
                    result = action(state)
                except Exception as error:
                    span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                    raise
            run.artifacts = {**(run.artifacts or {}), key: result}
            store._audit(run.id, f"step:{run.id}:{key}", "step_completed", {
                "step": name, "draft_version": revision + 1, "iteration": state.get("repairs", 0),
                "prompt_version": PROMPT_VERSION,
            })
            db.commit()
            return result
        return node
    def ask(step, instruction, payload):
        return provider.generate(step, build_messages(instruction, payload))
    def retrieve(state):
        query = embedding_provider.embed([run.payload["brief"]], model)[0]
        matches = rank_entries(query, index.entries)
        if not matches:
            raise ValueError("No useful narrative techniques found")
        return {"techniques": [
            {k: v for k, v in item.items() if k not in {"vector", "group"}}
            for item in matches
        ]}
    def write(state):
        outline_key = f"{revision}:outline"
        outline = (run.artifacts or {}).get(outline_key)
        if outline is None:
            outline = ask("outline", (
            "Plan an original story for older Facebook readers. Establish a new cast, setting, "
            "conflict and a satisfying resolution before writing. Use abstract techniques. "
            'Produce this exact structure: {"outline":"short plot with resolution",'
            '"hooks":["first opening","second opening","third opening"],"selected_hook":0}. '
            "Hooks must be exactly three strings and selected_hook must be an integer from zero to two."
        ), {"brief": writing_brief, "techniques": state["techniques"], "revision_note": note, "previous_draft": previous_draft})
        outline = validate_outline(outline)
        run.artifacts = {**(run.artifacts or {}), outline_key: outline}
        db.commit()
        draft = ask("draft", (
            "Write a complete original story continuing the selected hook in the requested language and target word count. "
            "For a revision, preserve the existing story except where the user's note requires changes. "
            "Use the selected opening and resolve its specific curiosity. Keep relationships and "
            "timeline consistent. Return title, story, caption. Caption is a verbatim opening prefix. "
            + TITLE_GUIDANCE
        ), {"brief": writing_brief, "plan": outline, "selected_hook_text": outline["hooks"][outline["selected_hook"]], "revision_note": note, "previous_draft": previous_draft})
        return {"outline": outline, "draft": compose_draft(outline, draft), "repairs": 0}
    def opening_qa(state):
        opening = opening_view(state["draft"])
        # Never pass writer messages, RAG, brief, outline or earlier feedback to this reviewer.
        messages = build_opening_review(**opening, language=run.payload["language"])
        return {"qa": validate_opening_qa(provider.generate("qa_opening", messages))}
    def repair(state):
        result = ask("repair_opening", (
            "Improve only this title and opening hook using the editor's specific feedback. "
            "Preserve the hook's facts, characters, tense, point of view and transition into the existing story. "
            "The plot is context for truthfulness; do not invent events absent from it or spoil its resolution. "
            'Return exactly {"title":"improved title","hook":"improved opening"}. '
            + TITLE_GUIDANCE
        ), {**opening_view(state["draft"]), "qa": state["qa"],
            "plot": state["outline"]["outline"], "language": run.payload["language"]})
        return {"draft": apply_opening_repair(state["draft"], result),
                "repairs": state.get("repairs", 0) + 1}
    graph = create_opening_graph(
        cached("retrieve", retrieve), cached("write", write),
        cached("opening_qa", opening_qa), cached("repair_opening", repair),
    )
    Path("var").mkdir(exist_ok=True)
    with sqlite3.connect("var/studio-checkpoints.db", check_same_thread=False) as connection:
        compiled = graph.compile(checkpointer=SqliteSaver(connection))
        config = {"configurable": {"thread_id": f"{run.id}:{revision}:opening-v1"}}
        snapshot = compiled.get_state(config)
        if snapshot.tasks and any(task.interrupts for task in snapshot.tasks):
            result = snapshot.values
        else:
            result = compiled.invoke(None if snapshot.values else {"run_id": run.id}, config)
        if result.get("draft"):
            store.save_draft(run.id, {
                **result["draft"], "outline": result.get("outline"),
                "qa": result.get("qa"), "repairs": result.get("repairs", 0),
                "techniques": result.get("techniques"),
            })


def resume_saved_review(run_id, draft_version, decision):
    """Complete the paused graph using a durable business review decision."""
    path = Path("var/studio-checkpoints.db")
    if not path.exists():
        return False
    def unexpected_generation(state):
        raise RuntimeError("Review resume attempted a generation step")
    with sqlite3.connect(str(path), check_same_thread=False) as connection:
        saver = SqliteSaver(connection)
        # New runs have an isolated topology; previous reviews keep their original thread.
        for suffix, builder in [
            (":opening-v1", create_opening_graph(*([unexpected_generation] * 4))),
            ("", create_graph(*([unexpected_generation] * 6), needs_repair=lambda state: False)),
        ]:
            graph = builder.compile(checkpointer=saver)
            config = {"configurable": {"thread_id": f"{run_id}:{draft_version - 1}{suffix}"}}
            snapshot = graph.get_state(config)
            if any(task.interrupts for task in snapshot.tasks):
                graph.invoke(Command(resume=decision), config)
                return True
        return False

def sync_review_decisions(db, run_id=None):
    """Retry the second database write after a business decision is committed."""
    from sqlalchemy import exists, literal
    from sqlalchemy.orm import aliased
    from studio_worker.telemetry import event
    reviewed = aliased(StudioAudit)
    synced = aliased(StudioAudit)
    query = select(reviewed).where(
        reviewed.event == "reviewed",
        ~exists().where(synced.operation_id == literal("checkpoint:") + reviewed.operation_id),
    )
    if run_id:
        query = query.where(reviewed.run_id == run_id)
    decisions = db.scalars(query.order_by(reviewed.created_at).limit(20)).all()
    for decision in decisions:
        try:
            resume_saved_review(decision.run_id, decision.data["draft_version"], decision.data)
            db.add(StudioAudit(
                run_id=decision.run_id, operation_id="checkpoint:" + decision.operation_id,
                event="checkpoint_synced", data={"review_id": decision.id}, actor="system",
            ))
            db.commit()
        except Exception:
            db.rollback()
            event("review.checkpoint_failed", run_id=decision.run_id, error_code="checkpoint_sync_error")
