from studio_worker.prompts import build_messages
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
