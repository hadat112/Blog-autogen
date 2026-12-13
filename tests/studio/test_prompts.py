from studio_worker.prompts import (
    HOOK_REVIEW_PROMPT,
    HOOK_WRITING_RULES,
    OPENING_REVIEW_PROMPT,
    PROMPTS_DIR,
    SYSTEM_PROMPT,
    build_hook_review,
    build_messages,
    build_opening_review,
    compose_prompts,
    load_prompt,
)
from studio_worker.writing_rules import HOOK_CANDIDATE_RULES, STORY_LOCALE_RULES
from app.domain.ai_usage import prompt_cache_usage


def test_same_draft_has_identical_prefix_across_summary_and_qa():
    draft = {"story": "An opening.\n\nA complete story.", "title": "Title", "caption": "An opening."}
    summary = build_messages("Summarize", {"draft": draft})
    qa = build_messages("Review", {"source_matches": [], "draft": dict(reversed(list(draft.items())))})
    assert summary[:2] == qa[:2]
    assert summary[2] != qa[2]
    assert "complete story" in summary[1]["content"]


def test_dynamic_metadata_stays_after_reference_and_hook_input_stays_short():
    full = build_messages("Review", {"draft": {"title": "T", "story": "Long body", "qa": {"status": "issues"}}, "request_id": "request-123"})
    assert "request-123" not in str(full[:2])
    assert "issues" not in full[1]["content"]
    assert "draft_metadata" in full[-1]["content"]
    assert "issues" in full[-1]["content"]
    hook = build_messages("Review opening", {"opening": "A strange event."})
    assert "Long body" not in str(hook)


def test_deepseek_and_openai_cache_counters_are_normalized():
    assert prompt_cache_usage({"prompt_tokens": 100, "prompt_cache_hit_tokens": 64,
                               "prompt_cache_miss_tokens": 36}) == {"reported": True, "hit_tokens": 64, "miss_tokens": 36}
    assert prompt_cache_usage({"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 80}}) == {
        "reported": True, "hit_tokens": 80, "miss_tokens": 20}
    assert prompt_cache_usage({"prompt_tokens": 100})["reported"] is False


def test_all_markdown_prompts_load_and_compose():
    files = sorted(PROMPTS_DIR.glob("*.md"))
    assert len(files) >= 15
    for path in files:
        content = load_prompt(path.stem)
        assert content and not content.startswith("\n") and not content.endswith("\n")
    assert SYSTEM_PROMPT == load_prompt("system")
    assert HOOK_WRITING_RULES == load_prompt("hook_rules")
    assert HOOK_CANDIDATE_RULES == load_prompt("hook_candidates")
    assert STORY_LOCALE_RULES == load_prompt("story_locale")
    assert HOOK_REVIEW_PROMPT == load_prompt("hook_review")
    assert OPENING_REVIEW_PROMPT == load_prompt("opening_review")
    assert build_hook_review("A hook.")[0]["content"] == HOOK_REVIEW_PROMPT
    assert build_opening_review("Title", "A hook.", "English")[0]["content"] == OPENING_REVIEW_PROMPT
    assert compose_prompts("A", "", "B") == "A\n\nB"
    rendered = load_prompt("novelty_ideas", FINGERPRINT_SCHEMA='{"premise":"x"}')
    assert '{"premise":"x"}' in rendered
    assert "{{FINGERPRINT_SCHEMA}}" not in rendered
