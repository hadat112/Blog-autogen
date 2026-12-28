from __future__ import annotations

from typing import Any


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _word_count(text: str) -> int:
    return len(text.split()) if text else 0


def project_account(raw: dict[str, Any]) -> dict[str, Any]:
    acc_type = str(raw.get("type") or "")
    config = raw.get("config") if isinstance(raw.get("config"), dict) else {}
    out: dict[str, Any] = {
        "id": raw.get("id"),
        "name": raw.get("name"),
        "type": acc_type,
    }
    if acc_type == "ai":
        out["model"] = config.get("text_model") or config.get("model")
        out["base_url"] = config.get("base_url")
    elif acc_type == "wp":
        out["site_url"] = config.get("site_url") or config.get("url")
    elif acc_type == "fb":
        out["page_id"] = config.get("page_id")
    elif acc_type == "tg":
        out["chat_id"] = config.get("chat_id")
    return out


def project_pipeline(raw: dict[str, Any]) -> dict[str, Any]:
    step_accounts = raw.get("step_accounts") if isinstance(raw.get("step_accounts"), dict) else {}
    return {
        "id": raw.get("id"),
        "name": raw.get("name"),
        "type": raw.get("type"),
        "language": raw.get("language"),
        "is_active": bool(raw.get("is_active", True)),
        "wp_category_id": raw.get("wp_category_id"),
        "channels": {
            "ai": bool(step_accounts.get("ai")),
            "wp": bool(step_accounts.get("wp")),
            "fb": bool(step_accounts.get("fb")),
            "tg": bool(step_accounts.get("tg")),
        },
    }


def _extract_published_urls(outputs: dict[str, Any]) -> dict[str, str]:
    urls: dict[str, str] = {}
    for channel in ("wordpress", "wp", "facebook", "fb", "telegram", "tg"):
        entry = outputs.get(channel)
        if isinstance(entry, dict):
            url = entry.get("url") or entry.get("link") or entry.get("post_url") or entry.get("wp_url")
            if url:
                key = {"wp": "wordpress", "fb": "facebook", "tg": "telegram"}.get(channel, channel)
                urls[key] = str(url)
    for direct_key, channel in (("wp_url", "wordpress"), ("post_url", "wordpress"), ("facebook_url", "facebook")):
        if outputs.get(direct_key) and channel not in urls:
            urls[channel] = str(outputs[direct_key])
    return urls


def _extract_log_text(entry: Any) -> str | None:
    if isinstance(entry, dict):
        text = entry.get("detail") or entry.get("message")
        if text is None:
            return None
        cleaned = str(text).strip()
        if not cleaned:
            return None
        step = str(entry.get("step_name") or "").strip()
        return f"{step}: {cleaned}" if step else cleaned
    if entry is None:
        return None
    cleaned = str(entry).strip()
    return cleaned or None


def _extract_job_error(raw: dict[str, Any]) -> str | None:
    if raw.get("error"):
        return _truncate(str(raw["error"]), 300)
    outputs = raw.get("outputs") if isinstance(raw.get("outputs"), dict) else {}
    if outputs.get("error"):
        return _truncate(str(outputs["error"]), 300)
    if raw.get("status") == "failed":
        logs = raw.get("logs") or []
        for entry in reversed(logs):
            msg = _extract_log_text(entry)
            if msg:
                return _truncate(msg, 300)
    return None


def project_job(
    raw: dict[str, Any],
    *,
    include_logs: bool = False,
    include_failed_logs: bool = True,
) -> dict[str, Any]:
    outputs = raw.get("outputs") if isinstance(raw.get("outputs"), dict) else {}
    status = str(raw.get("status") or "")
    result: dict[str, Any] = {
        "job_id": raw.get("id"),
        "status": status,
        "workflow_type": raw.get("workflow_type"),
        "pipeline_id": raw.get("pipeline_id"),
        "pipeline_name": raw.get("pipeline_name"),
        "current_step": raw.get("current_step"),
        "progress": raw.get("progress", 0),
        "draft_id": raw.get("draft_id"),
        "published_urls": _extract_published_urls(outputs),
        "error": _extract_job_error(raw),
    }
    if include_logs or (include_failed_logs and status == "failed"):
        raw_logs = raw.get("logs") if isinstance(raw.get("logs"), list) else []
        recent = []
        for entry in raw_logs[-3:]:
            text = _extract_log_text(entry)
            if text:
                recent.append(_truncate(text, 240))
        result["recent_logs"] = recent
    return result


def project_studio_run_list_item(raw: dict[str, Any]) -> dict[str, Any]:
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
    brief = str(payload.get("brief") or "")
    return {
        "run_id": raw.get("id"),
        "status": raw.get("status"),
        "step": raw.get("step"),
        "draft_version": raw.get("draft_version"),
        "brief_preview": _truncate(brief, 120),
        "error": raw.get("error"),
        "created_at": raw.get("created_at"),
    }


def _select_revision(raw: dict[str, Any], version: int | None = None) -> dict[str, Any] | None:
    revisions = raw.get("revisions") if isinstance(raw.get("revisions"), list) else []
    if not revisions:
        return None
    if version is not None:
        for rev in revisions:
            if rev.get("version") == version:
                return rev
        return None
    return max(revisions, key=lambda r: int(r.get("version") or 0))


def _revision_parts(content: dict[str, Any]) -> dict[str, str]:
    story = str(content.get("story") or "")
    hook = str(content.get("hook") or (story.split("\n\n")[0] if story else ""))
    part1 = str(content.get("part_1") or content.get("caption") or hook)
    part2 = str(content.get("part_2") or (story[len(part1):].lstrip("\n") if story.startswith(part1) else ""))
    return {
        "title": str(content.get("title") or ""),
        "hook": hook,
        "part1": part1,
        "part2": part2,
        "full": story,
    }


def project_studio_run(raw: dict[str, Any]) -> dict[str, Any]:
    revisions = raw.get("revisions") if isinstance(raw.get("revisions"), list) else []
    latest = _select_revision(raw)
    content = latest.get("content") if isinstance(latest, dict) and isinstance(latest.get("content"), dict) else {}
    parts = _revision_parts(content) if content else {"title": "", "hook": "", "part1": "", "part2": "", "full": ""}
    usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
    return {
        "run_id": raw.get("id"),
        "status": raw.get("status"),
        "step": raw.get("step"),
        "draft_version": raw.get("draft_version"),
        "title": parts["title"],
        "hook": parts["hook"],
        "word_count": _word_count(parts["full"]),
        "part1_words": _word_count(parts["part1"]),
        "part2_words": _word_count(parts["part2"]),
        "available_versions": [r.get("version") for r in revisions],
        "usage_summary": {
            "calls": usage.get("calls", 0),
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
        },
        "publication": raw.get("publication"),
        "error": raw.get("error"),
    }


def extract_studio_section(
    raw: dict[str, Any],
    *,
    section: str,
    version: int | None = None,
) -> dict[str, Any]:
    rev = _select_revision(raw, version=version)
    if rev is None or not isinstance(rev.get("content"), dict):
        return {
            "ok": False,
            "error_code": "not_found",
            "message": f"Revision version {version} not found for run {raw.get('id')}.",
        }
    parts = _revision_parts(rev["content"])
    if section not in ("hook", "part1", "part2", "full"):
        return {
            "ok": False,
            "error_code": "bad_request",
            "message": f"Unsupported section '{section}'. Use one of: hook, part1, part2, full.",
        }
    text = parts[section]
    return {
        "ok": True,
        "run_id": raw.get("id"),
        "version": rev.get("version"),
        "section": section,
        "title": parts["title"],
        "content": text,
        "word_count": _word_count(text),
    }


def project_studio_distribution(raw: dict[str, Any]) -> dict[str, Any]:
    translations = []
    for item in raw.get("translations") or []:
        progress = item.get("progress") if isinstance(item.get("progress"), dict) else {}
        translations.append({
            "id": item.get("id"),
            "language": item.get("language"),
            "status": item.get("status"),
            "model": item.get("model"),
            "source_words": progress.get("source_words", 0),
            "output_words": progress.get("output_words", 0),
            "error": item.get("error"),
        })

    deliveries = []
    for item in raw.get("deliveries") or []:
        status = str(item.get("status") or "")
        deliveries.append({
            "id": item.get("id"),
            "translation_id": item.get("translation_id"),
            "pipeline_id": item.get("pipeline_id"),
            "pipeline_name": item.get("pipeline_name"),
            "language": item.get("language"),
            "status": status,
            "post_id": item.get("wp_post_id"),
            "post_url": item.get("wp_url"),
            "error": item.get("error"),
            "needs_reconciliation": status in {"unknown", "publish_unknown"},
        })

    return {
        "run_id": raw.get("run_id"),
        "draft_version": raw.get("draft_version"),
        "latest_version": raw.get("latest_version"),
        "source_title": raw.get("source_title"),
        "translations": translations,
        "deliveries": deliveries,
    }
