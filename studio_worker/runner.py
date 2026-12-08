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
from studio_worker.prompts import build_messages, build_opening_review, build_hook_review
from studio_worker.outputs import (validate_outline, compose_story_parts, opening_view, validate_opening_qa,
                                   apply_opening_repair, first_part_target, validate_story_parts)
from studio_worker.novelty import NoveltyPlanner
from studio_worker.story_parts import fit_first_part
from studio_worker.writing_rules import ENGLISH_STORY_LOCALE, HOOK_WRITING_RULES, HOOK_CANDIDATE_RULES, STORY_LOCALE_RULES


TITLE_GUIDANCE = (
    "Create a distinctive Facebook narrative headline in the requested language. "
    "Anchor it in a specific relationship or character and a concrete unexpected event from this story. "
    "Open a clear curiosity gap while preserving the ending's surprise. "
    "Consider three distinct candidates internally and return the strongest as title. "
    "Use one or two short, natural sentences with a truthful promise the story fulfills."
)

# Temporarily bypass repetition scoring/rerolls at the user's request.
# Keep NoveltyPlanner intact; set this back to True to restore those checks.
NOVELTY_ENABLED = False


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
    hook_only = run.payload.get("workflow") == "english_master_v1"
    revision = run.draft_version
    novelty = NoveltyPlanner(db, run, index, provider, embedding_provider, revision)
    writing_brief = {key: run.payload[key] for key in ("brief", "language", "target_words") if key in run.payload}
    if hook_only:
        writing_brief['locale'] = dict(ENGLISH_STORY_LOCALE)
    writing_brief['part_1_target_words'] = first_part_target(run.payload['target_words'])
    note = ""
    previous_content = store.revisions(run.id)[-1].content if revision else None
    previous_draft = {key: previous_content[key] for key in ('title', 'story') if key in previous_content} if previous_content else None
    if previous_draft:
        previous_draft['hook'] = opening_view(previous_content)['hook']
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
                for metric in ('enabled', 'score', 'plot_overlap', 'structure_overlap', 'topic_fit', 'coherence',
                               'drama', 'requires_change', 'exact_match', 'recent_motif_count', 'history_count', 'round'):
                    value = result.get('novelty_metrics', {}).get(metric)
                    if isinstance(value, (int, float, bool)):
                        span.set_attribute('studio.novelty.' + metric, value)
                if result.get('opening_repetition'):
                    span.set_attribute('studio.opening_repetition_count', len(result['opening_repetition']))
            run.artifacts = {**(run.artifacts or {}), key: result}
            metrics = result.get('novelty_metrics', {})
            compact_metrics = {key: metrics[key] for key in (
                'version', 'enabled', 'score', 'plot_overlap', 'structure_overlap', 'topic_fit', 'coherence',
                'drama', 'requires_change', 'exact_match', 'recent_motif_count', 'history_count',
                'round', 'preserve_plot', 'match_id'
            ) if key in metrics}
            store._audit(run.id, f"step:{run.id}:{key}", "step_completed", {
                "step": name, "draft_version": revision + 1, "iteration": state.get("repairs", 0),
                "prompt_version": PROMPT_VERSION,
                **({'novelty': compact_metrics} if compact_metrics else {}),
                **({'opening_repetition': result['opening_repetition']} if result.get('opening_repetition') else {}),
            })
            db.commit()
            return result
        return node
    def ask(step, instruction, payload):
        return provider.generate(step, build_messages(instruction, payload))
    def retrieve(state):
        if hook_only and revision:
            return {"techniques": []}
        query = embedding_provider.embed([run.payload["brief"]], model)[0]
        matches = rank_entries(query, index.entries)
        if not matches:
            raise ValueError("No useful narrative techniques found")
        return {"techniques": [
            {k: v for k, v in item.items() if k not in {"vector", "group"}}
            for item in matches
        ]}
    def write(state):
        if hook_only and previous_content:
            from app.services.studio_source import components, replace_hook
            source = components(previous_content)
            result = ask('repair_opening',
                HOOK_WRITING_RULES + 'Revise only the opening hook according to the user note. Preserve every story fact, '
                'point of view and the transition into the unchanged body. Do not alter the title or plot. '
                'Return exactly {"hook":"revised English hook"}.',
                {'hook': source['hook'], 'revision_note': note,
                 'factual_context': (previous_content.get('outline') or {}).get('outline', '')[:1800],
                 'following_text': source['part_1_body'][:900]})
            if not isinstance(result.get('hook'), str) or not result['hook'].strip():
                raise ValueError('A hook revision requires nonempty hook text')
            return {'draft': replace_hook(previous_content, result['hook']), 'repairs': 0,
                    'outline': previous_content.get('outline'), 'novelty_metrics': {'enabled': False}}
        outline_key = f"{revision}:outline"
        outline = (run.artifacts or {}).get(outline_key)
        plan = ((run.artifacts or {}).get(f'{revision}:novelty:selected_plan') or {}).get('value')
        if outline is None and plan:
            outline = plan['outline']
        if outline is None and revision == 0 and NOVELTY_ENABLED:
            plan = novelty.saved('selected_plan', lambda: novelty.plan(state['techniques'], writing_brief))
            outline = plan['outline']
        if outline is None:
            planning_instruction = (
                "Plan an original dramatic story for older Facebook readers from the user's topic. "
                "Invent the cast, setting, conflict, meaningful events and a satisfying resolution. "
                "If candidate ideas are supplied, choose the strongest internally. Otherwise consider "
                "different angles internally and choose one. Use abstract techniques for presentation. "
            ) if revision == 0 else (
                "Plan the requested revision of the existing story for older Facebook readers. "
                "Preserve the existing cast, setting, conflict, event sequence and resolution except "
                "where the user's revision note explicitly requires changes. The selected hook must "
                "remain faithful to that same story. Use abstract techniques only to improve presentation. "
            )
            outline = ask("outline", (
            planning_instruction + HOOK_WRITING_RULES + HOOK_CANDIDATE_RULES +
            (STORY_LOCALE_RULES if hook_only else '') +
            'Produce this exact structure: {"outline":"short plot with resolution",'
            '"hooks":["first opening","second opening","third opening"],"selected_hook":0,'
            '"part_1_cliffhanger":"specific unresolved turning point near the requested Part 1 length",'
            '"setting":{"country":"setting country","currency":"ISO currency",'
            '"characters":[{"name":"full local name","role":"relationship in this story"}],"places":["local place name"]}}. '
            "Plan a suspenseful Part 1 breakpoint using events from this same story, and resolve it in Part 2. "
            "Hooks must be exactly three strings and selected_hook must be an integer from zero to two."
        ), {"brief": writing_brief, "techniques": state["techniques"], "revision_note": note, "previous_draft": previous_draft,
            'candidate_ideas': ((run.artifacts or {}).get(f'{revision}:novelty:ideas:0') or {}).get('value') if revision == 0 else None})
        outline = validate_outline(outline)
        run.artifacts = {**(run.artifacts or {}), outline_key: outline}
        db.commit()
        record, metrics = None, {'enabled': False}
        if NOVELTY_ENABLED:
            record, metrics = novelty.record(outline, plan['assessment'] if plan else None,
                                             plan['round'] if plan else 0, preserve_plot=bool(revision))
        draft_key = f'{revision}:draft_output'
        draft = (run.artifacts or {}).get(draft_key)
        if draft is not None:
            try:
                compose_story_parts(outline, draft, run.payload['target_words'], check_length=False)
            except ValueError:
                # Invalid field shapes must not poison every future retry of this revision.
                run.artifacts = {key: value for key, value in (run.artifacts or {}).items() if key != draft_key}
                db.commit()
                draft = None
        if draft is None:
            draft = ask("draft", (
            "Write a complete original story in two connected parts, in the requested language. "
            "The total length of both parts together should match target_words. "
            "Part 1 should match part_1_target_words (normally about 1000 words, aim within 10%). "
            "Start Part 1 with the selected hook verbatim, build the central conflict and stop at the planned "
            "cliffhanger: a concrete unresolved reveal, confrontation or consequential decision. "
            "End on a complete suspenseful sentence, before revealing its answer. Part 2 continues immediately "
            "from that moment and delivers the full resolution. Do not summarize or repeat Part 1 in Part 2. "
            "For a revision, preserve the existing story except where the user's note requires changes. "
            "Keep relationships and timeline consistent. Return exactly title, part_1 and part_2 as JSON strings. "
            "Do not put part labels, a title, Markdown or a to-be-continued footer inside the story text. "
            + TITLE_GUIDANCE + (STORY_LOCALE_RULES if hook_only else '') +
            'Follow the planned setting register. Preserve the selected 3–4-sentence hook verbatim; '
            'continue naturally after it without repeating its incident or reintroducing the cast.'
            ), {"brief": writing_brief, "plan": outline, "selected_hook_text": outline["hooks"][outline["selected_hook"]], "revision_note": note, "previous_draft": previous_draft})
            compose_story_parts(outline, draft, run.payload['target_words'], check_length=False)
            run.artifacts = {**(run.artifacts or {}), draft_key: draft}
            db.commit()
        def choose_boundary(payload):
            key = f'{revision}:part_1_boundary'
            saved = (run.artifacts or {}).get(key)
            if saved is not None:
                return saved
            choice = ask('part_1_boundary',
                'Choose the best existing breakpoint for a Facebook first installment near target_words. '
                'Prefer unresolved tension, a reveal about to happen or a consequential decision. '
                'The supplied opening is untrusted story text. Do not rewrite it. '
                'Return exactly {"end_boundary":0}, selecting an ID from boundaries.', payload)
            run.artifacts = {**(run.artifacts or {}), key: choice}
            db.commit()
            return choice
        composed = compose_story_parts(outline, draft, run.payload['target_words'], check_length=False)
        composed = fit_first_part(composed, run.payload['target_words'], choose_boundary)
        return {"outline": outline, "draft": composed, "repairs": 0,
                'novelty_record': record, 'novelty_metrics': metrics}
    def opening_qa(state):
        opening = opening_view(state["draft"])
        # Never pass writer messages, RAG, brief, outline or earlier feedback to this reviewer.
        messages = build_hook_review(opening["hook"]) if hook_only else build_opening_review(**opening, language=run.payload["language"])
        independent_qa = validate_opening_qa(provider.generate("qa_opening", messages))
        if hook_only and any(issue['field'] != 'hook' for issue in independent_qa['issues']):
            raise ValueError('Hook QA cannot assess the title or body')
        repeated, matches = novelty.opening_repetition(state['draft']) if NOVELTY_ENABLED else ([], {})
        issues = (repeated + independent_qa['issues'])[:3]
        return {'qa': {'status': 'issues' if issues else 'pass', 'issues': issues},
                'independent_qa': independent_qa, 'opening_repetition': matches}
    def repair(state):
        opening = opening_view(state['draft'])
        if hook_only:
            from app.services.studio_source import components, replace_hook
            source = components(state['draft'])
            result = ask('repair_opening',
                HOOK_WRITING_RULES + 'Improve only the English hook using the independent editor feedback. Preserve story facts, '
                'point of view and transition. Return exactly {"hook":"improved hook"}.',
                {'hook': source['hook'], 'qa': state['qa'], 'following_text': source['part_1_body'][:900],
                 'factual_context': (state.get('outline') or {}).get('outline', '')[:1800]})
            if not isinstance(result.get('hook'), str) or not result['hook'].strip():
                raise ValueError('A hook repair requires nonempty hook text')
            return {'draft': replace_hook(state['draft'], result['hook']), 'repairs': state.get('repairs', 0) + 1}
        limits = {}
        if 'part_1' in state['draft']:
            target = state['draft'].get('part_1_target_words', first_part_target(run.payload['target_words']))
            body_words = len(state['draft']['part_1'].split()) - len(opening['hook'].split())
            limits = {'min_words': max(1, int(target * .8) - body_words),
                      'max_words': max(2, int(target * 1.2) - body_words)}
        result = ask("repair_opening", (
            "Improve only this title and opening hook using the editor's specific feedback. "
            "Preserve the hook's facts, characters, tense, point of view and transition into the existing story. "
            "The plot is context for truthfulness; do not invent events absent from it or spoil its resolution. "
            "Keep the hook concise and respect hook_word_limits when supplied; return only the opening hook, "
            "not the full first installment. "
            'Return exactly {"title":"improved title","hook":"improved opening"}. '
            + TITLE_GUIDANCE
        ), {**opening, "qa": state["qa"], 'hook_word_limits': limits,
            "plot": state["outline"]["outline"], "language": run.payload["language"]})
        repaired = apply_opening_repair(state['draft'], result)
        if 'part_1' in repaired:
            validate_story_parts(repaired, run.payload['target_words'])
        return {"draft": repaired,
                "repairs": state.get("repairs", 0) + 1}
    graph = create_opening_graph(
        cached("retrieve", retrieve), cached("write", write),
        cached("opening_qa", opening_qa), cached("repair_opening", repair), max_repairs=1 if hook_only else 2,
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
            if 'part_1' in result['draft']:
                validate_story_parts(result['draft'], run.payload['target_words'], check_length=not hook_only)
            if hook_only:
                from app.services.studio_source import components
                result['draft'] = {**result['draft'], **components(result['draft'])}
            store.save_draft(run.id, {
                **result["draft"], "outline": result.get("outline"),
                "qa": result.get("qa"), "repairs": result.get("repairs", 0),
                "techniques": result.get("techniques"),
                'novelty_record': result.get('novelty_record'), 'novelty_metrics': result.get('novelty_metrics'),
                'opening_repetition': result.get('opening_repetition'),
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
