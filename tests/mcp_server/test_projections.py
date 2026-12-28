from mcp_server.projections import (
    extract_studio_section,
    project_account,
    project_job,
    project_pipeline,
    project_studio_distribution,
    project_studio_run,
)


def test_project_account_redacts_secrets_for_all_types():
    ai = project_account({
        "id": "a1",
        "name": "DeepSeek",
        "type": "ai",
        "config": {"api_key": "sk-secret", "text_model": "deepseek-chat", "base_url": "https://api.example.com"},
    })
    assert ai == {"id": "a1", "name": "DeepSeek", "type": "ai", "model": "deepseek-chat", "base_url": "https://api.example.com"}
    assert "sk-secret" not in str(ai)

    wp = project_account({
        "id": "w1",
        "name": "CZ Site",
        "type": "wp",
        "config": {"site_url": "https://site.cz", "username": "admin", "app_password": "secret-pw"},
    })
    assert wp == {"id": "w1", "name": "CZ Site", "type": "wp", "site_url": "https://site.cz"}
    assert "secret-pw" not in str(wp)

    fb = project_account({
        "id": "f1",
        "name": "FB Page",
        "type": "fb",
        "config": {"page_id": "12345", "access_token": "EAAB-secret"},
    })
    assert fb == {"id": "f1", "name": "FB Page", "type": "fb", "page_id": "12345"}

    tg = project_account({
        "id": "t1",
        "name": "TG Bot",
        "type": "tg",
        "config": {"chat_id": "-100999", "bot_token": "123:secret"},
    })
    assert tg == {"id": "t1", "name": "TG Bot", "type": "tg", "chat_id": "-100999"}


def test_project_pipeline_is_compact():
    raw = {
        "id": "p1",
        "name": "Czech News",
        "type": "article",
        "language": "Czech",
        "is_active": True,
        "wp_category_id": "12",
        "step_accounts": {"ai": "a1", "wp": "w1"},
        "settings": {"prompt": "Very long prompt " * 500},
    }
    projected = project_pipeline(raw)
    assert projected == {
        "id": "p1",
        "name": "Czech News",
        "type": "article",
        "language": "Czech",
        "is_active": True,
        "wp_category_id": "12",
        "channels": {"ai": True, "wp": True, "fb": False, "tg": False},
    }


def test_project_job_extracts_urls_and_caps_logs():
    raw = {
        "id": "j1",
        "status": "failed",
        "workflow_type": "article_v1",
        "pipeline_id": "p1",
        "pipeline_name": "Czech News",
        "current_step": "publish_wordpress",
        "progress": 80,
        "draft_id": "d1",
        "outputs": {
            "wordpress": {"url": "https://site.cz/post-1", "post_id": 42},
            "translated_content": "huge text " * 2000,
        },
        "logs": [
            {"timestamp": "2026-12-28T00:00:01Z", "step_name": "fetch", "progress": 10, "detail": "Fetched source", "event": "step"},
            {"timestamp": "2026-12-28T00:00:02Z", "step_name": "translate", "progress": 50, "detail": None, "event": "step"},
            {"timestamp": "2026-12-28T00:00:03Z", "step_name": "publish_wordpress", "progress": 80, "detail": "x" * 400, "event": "error"},
        ],
    }
    projected = project_job(raw)
    assert projected["published_urls"] == {"wordpress": "https://site.cz/post-1"}
    assert "translated_content" not in str(projected)
    assert len(projected["recent_logs"]) == 2
    assert projected["recent_logs"][0] == "fetch: Fetched source"
    assert projected["recent_logs"][-1].startswith("publish_wordpress: ")
    assert len(projected["recent_logs"][-1]) <= 243
    assert "None" not in projected["recent_logs"]
    assert projected["error"] is not None
    assert projected["error"].startswith("publish_wordpress: ")

    empty_detail_failed = {
        "id": "j2",
        "status": "failed",
        "logs": [{"timestamp": "2026-12-28T00:00:01Z", "step_name": "fetch", "progress": 10, "detail": None, "event": "error"}],
    }
    projected_empty = project_job(empty_detail_failed)
    assert projected_empty["error"] is None
    assert projected_empty["recent_logs"] == []

    list_projected = project_job(raw, include_logs=False, include_failed_logs=False)
    assert "recent_logs" not in list_projected


def test_project_studio_run_omits_full_body_and_section_reader_works():
    body_text = " ".join(["word"] * 2500)
    raw = {
        "id": "r1",
        "status": "awaiting_review",
        "step": "review",
        "draft_version": 2,
        "payload": {"brief": "A dramatic twist"},
        "error": None,
        "usage": {"calls": 3, "input_tokens": 1000, "output_tokens": 2000},
        "publication": None,
        "revisions": [
            {"version": 1, "content": {"title": "Old", "hook": "Old hook", "part_1": "Old hook p1", "part_2": "p2", "story": "Old hook p1\n\np2"}},
            {
                "version": 2,
                "content": {
                    "title": "My Story",
                    "hook": "Hook line.",
                    "part_1": "Hook line. Part one body.",
                    "part_2": body_text,
                    "story": f"Hook line. Part one body.\n\n{body_text}",
                },
            },
        ],
    }
    summary = project_studio_run(raw)
    assert summary["title"] == "My Story"
    assert summary["hook"] == "Hook line."
    assert summary["word_count"] > 2500
    assert summary["available_versions"] == [1, 2]
    assert body_text not in str(summary)

    part1 = extract_studio_section(raw, section="part1")
    assert part1["version"] == 2
    assert part1["content"] == "Hook line. Part one body."

    hook_v1 = extract_studio_section(raw, section="hook", version=1)
    assert hook_v1["content"] == "Old hook"


def test_project_studio_distribution_omits_translated_content_and_flags_unknown():
    raw = {
        "run_id": "r1",
        "draft_version": 2,
        "latest_version": 2,
        "source_title": "My Story",
        "translations": [
            {
                "id": "tr1",
                "language": "czech",
                "status": "ready",
                "model": "deepseek-chat",
                "content": {"story": "Very long czech translation " * 1000},
                "progress": {"source_words": 3000, "output_words": 2950},
                "error": None,
            }
        ],
        "deliveries": [
            {
                "id": "del1",
                "translation_id": "tr1",
                "pipeline_id": "p1",
                "pipeline_name": "Czech Site",
                "language": "Czech",
                "status": "unknown",
                "wp_post_id": None,
                "wp_url": None,
                "error": "Timeout after POST",
            }
        ],
    }
    projected = project_studio_distribution(raw)
    assert "Very long czech translation" not in str(projected)
    assert projected["translations"][0]["output_words"] == 2950
    assert projected["deliveries"][0]["needs_reconciliation"] is True
