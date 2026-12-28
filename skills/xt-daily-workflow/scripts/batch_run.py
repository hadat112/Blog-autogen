#!/usr/bin/env python3
"""Batch runner for daily/YYYY-MM-DD/index.json using local Story Autogen HTTP API."""
from __future__ import annotations

import argparse
import fcntl
import http.client
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any

LANG_ALIASES: dict[str, tuple[str, ...]] = {
    "bg": ("bg", "bulgarian", "bulgaria"),
    "cs": ("cs", "cz", "czech", "sex", "sec"),
    "da": ("da", "dk", "danish", "denmark"),
    "es": ("es", "spanish", "tbn", "spain"),
    "fi": ("fi", "finnish", "finland"),
    "fr": ("fr", "french", "france"),
    "hr": ("hr", "croatian", "croatia", "crotia"),
    "hu": ("hu", "hungarian", "hungary"),
    "it": ("it", "italian", "italia", "italy"),
    "lt": ("lt", "lithuanian", "lithuania", "litva"),
    "nl": ("nl", "dutch", "ha lan", "hà lan 2", "netherlands"),
    "pl": ("pl", "polish", "poland", "balan"),
    "pt": ("pt", "portuguese", "portugal", "bdn", "bđn"),
    "ro": ("ro", "romanian", "romania"),
    "sv": ("sv", "se", "swedish", "sweden"),
}

LANG_TO_CODE: dict[str, str] = {}
for _code, _names in LANG_ALIASES.items():
    for _name in _names:
        LANG_TO_CODE[_name] = _code

XT_ROOT = Path(__file__).resolve().parents[4]

TERMINAL_STATUSES = {"success", "failed", "cancelled"}


class ApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _request_json(
    api_url: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    url = api_url.rstrip("/") + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
            msg = (parsed.get("message") or parsed.get("detail") or body) if isinstance(parsed, dict) else body
        except ValueError:
            msg = body or exc.reason
        raise ApiError(f"HTTP {exc.code} on {path}: {msg}", exc.code) from exc
    except (ValueError, UnicodeError) as exc:
        raise ApiError(f"Invalid JSON response on {path}") from exc
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ApiError(
            f"Cannot connect to Story Autogen at {api_url} ({reason}). "
            "Start ./dev.sh or the Story Autogen app first."
        ) from exc


def _lang_code_for_pipeline(pipeline: dict[str, Any]) -> str:
    lang = str(pipeline.get("language") or "").strip().casefold()
    name = str(pipeline.get("name") or "").strip().casefold()
    if lang in LANG_TO_CODE:
        return LANG_TO_CODE[lang]
    if name in LANG_TO_CODE:
        return LANG_TO_CODE[name]
    return lang[:2] if len(lang) >= 2 else str(pipeline.get("id") or "")


def _is_eligible_default(pipeline: dict[str, Any]) -> bool:
    if not pipeline.get("is_active", True):
        return False
    if str(pipeline.get("type") or "").lower() == "crawl":
        return False
    sa = pipeline.get("step_accounts") or {}
    if not sa.get("wp"):
        return False
    if str(pipeline.get("language") or "").strip() and not sa.get("ai"):
        return False
    return True


def resolve_pipelines(
    all_pipelines: list[dict[str, Any]], requested: list[str],
) -> list[tuple[str, dict[str, Any]]]:
    eligible = [p for p in all_pipelines if _is_eligible_default(p)]
    selected = {}
    for token in requested:
        key = token.strip()
        if not key:
            continue
        low = key.casefold()
        exact_ids = [p for p in eligible if str(p["id"]) == key]
        names = [p for p in eligible if str(p.get("name", "")).strip().casefold() == low]
        code = LANG_TO_CODE.get(low, low)
        candidates = exact_ids or names or [p for p in eligible if _lang_code_for_pipeline(p) == code]
        if len(candidates) > 1:
            details = ", ".join(f"{p.get('name')} ({p['id']})" for p in candidates)
            raise ApiError(f"Ambiguous pipeline '{key}': {details}. Specify a pipeline ID.")
        if not candidates:
            raise ApiError(f"Eligible WordPress pipeline not found for '{key}'")
        match = candidates[0]
        selected[str(match["id"])] = (_lang_code_for_pipeline(match), match)
    return list(selected.values())


def _page_targets(
    pipelines: list[dict[str, Any]], allowed_ids: set[str] | None, data_root: Path | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    sys.path.insert(0, str(XT_ROOT))
    try:
        from pages_store import load_pages
        from settings_store import load_settings
    finally:
        sys.path.pop(0)

    data_root = data_root or XT_ROOT
    settings = load_settings(data_root)
    active_countries = {
        page["country_code"] for page in load_pages(data_root) if page.get("active", True)
    }
    eligible = [p for p in pipelines if _is_eligible_default(p)]
    targets = {}
    for country in sorted(active_countries):
        config = settings["countries"].get(country)
        if not config:
            raise ApiError(f"Missing country settings for active pages in {country}")
        selectors = {str(key).strip().casefold() for key in config["wp_keys"]}
        exact = [
            p for p in eligible
            if str(p["id"]).casefold() in selectors
            or str(p.get("name", "")).strip().casefold() in selectors
        ]
        codes = {LANG_TO_CODE.get(key, key) for key in selectors}
        matches = exact or [p for p in eligible if _lang_code_for_pipeline(p) in codes]
        if allowed_ids is not None:
            matches = [p for p in matches if str(p["id"]) in allowed_ids]
        if not matches and allowed_ids is None:
            raise ApiError(f"No eligible WordPress pipeline for active pages in {country}")
        if len(matches) > 1 and allowed_ids is None:
            raise ApiError(f"Ambiguous WordPress pipelines for {country}. Specify pipeline IDs.")
        for p in matches:
            targets[str(p["id"])] = (_lang_code_for_pipeline(p), p)
    return list(targets.values())


def atomic_write_json(path: Path, data: Any) -> None:
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _extract_wp_receipt(job: dict[str, Any]) -> dict[str, Any]:
    outputs = job.get("outputs") if isinstance(job.get("outputs"), dict) else {}
    wp = outputs.get("wordpress") if isinstance(outputs.get("wordpress"), dict) else {}
    url = outputs.get("wp_url") or wp.get("url") or wp.get("link") or outputs.get("post_url")
    raw_post_id = outputs.get("wp_post_id") or wp.get("post_id") or wp.get("id")
    post_id: int | str | None = raw_post_id
    if isinstance(raw_post_id, str) and raw_post_id.isdigit():
        post_id = int(raw_post_id)

    raw_warnings = outputs.get("warnings")
    warnings = [str(w) for w in raw_warnings] if isinstance(raw_warnings, list) else []
    uncertain = outputs.get("uncertain_deliveries")
    if isinstance(uncertain, list) and uncertain:
        warnings.append("uncertain_deliveries:" + ",".join(str(c) for c in uncertain))

    return {
        "post_id": post_id,
        "url": str(url) if url else None,
        "wp_status": outputs.get("wp_status") or wp.get("status"),
        "warnings": warnings,
        "uncertain_deliveries": uncertain if isinstance(uncertain, list) else [],
        "failed_step": outputs.get("failed_step"),
    }


def _extract_job_error(job: dict[str, Any]) -> str | None:
    if job.get("error"):
        return str(job["error"])[:300]
    outputs = job.get("outputs") if isinstance(job.get("outputs"), dict) else {}
    if outputs.get("error"):
        return str(outputs["error"])[:300]
    logs = job.get("logs") if isinstance(job.get("logs"), list) else []
    for entry in reversed(logs):
        if isinstance(entry, dict):
            msg = entry.get("detail") or entry.get("message")
            if msg:
                return str(msg)[:300]
        elif entry is not None:
            return str(entry)[:300]
    return None


def _has_published_receipt(entry: Any) -> bool:
    return isinstance(entry, dict) and bool(entry.get("url") or entry.get("post_id"))


def _target_receipt(published: dict, target: dict) -> dict:
    pipeline_id = str(target["pipeline_id"])
    pipeline_name = str(target["pipeline_name"]).strip().casefold()
    for key, entry in published.items():
        if not isinstance(entry, dict):
            continue
        if entry.get("pipeline_id") is not None:
            if str(entry["pipeline_id"]) == pipeline_id:
                return entry
        elif key == target.get("code") or target.get("code") is None:
            legacy_name = str(entry.get("pipeline") or "").strip().casefold()
            if legacy_name and legacy_name == pipeline_name and target.get("unique_name", True):
                return entry
            if not legacy_name and target.get("unique_code") and key == target["code"]:
                return entry
    return {}


def _merge_publication_into_index(index_path: Path, entry: dict, record: dict) -> None:
    items = json.loads(index_path.read_text(encoding="utf-8"))
    for item in items:
        if str(item.get("id") or "") != entry["item_id"]:
            continue
        published = item.get("published")
        if not isinstance(published, dict):
            published = item["published"] = {}
        code = entry["code"]
        existing = _target_receipt(published, entry)
        existing_key = next((key for key, value in published.items() if existing and value is existing), None)
        key = existing_key or (f"pipeline:{entry['pipeline_id']}" if published.get(code) else code)
        published[key] = record

        expected = entry.get("expected_targets")
        if expected:
            complete = all(_completed(_target_receipt(published, target)) for target in expected)
        else:
            legacy_codes = entry.get("expected_codes") or []
            complete = bool(legacy_codes) and all(_completed(published.get(c)) for c in legacy_codes)
        item["status"] = "done" if complete else "partial"
        atomic_write_json(index_path, items)
        return


def _completed(receipt: dict | None) -> bool:
    return _has_published_receipt(receipt) and not receipt.get("needs_verification") and receipt.get("status") not in ("needs_verification", "unknown")


def _pair(entry: dict) -> tuple[str, str]:
    return str(entry["item_id"]), str(entry["pipeline_id"])


@contextmanager
def _state_lock(state_path: Path):
    with state_path.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ApiError(f"Batch already running for {state_path.parent}") from None
        yield


def _load_state(state_path: Path, index_path: Path, api_url: str) -> dict:
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    saved_index = state.get("index_path")
    if saved_index and Path(saved_index).resolve() != index_path:
        raise ApiError("The saved batch belongs to a different index")
    saved_api = state.get("api_url")
    if saved_api and saved_api.rstrip("/") != api_url.rstrip("/"):
        raise ApiError(f"The saved batch belongs to {saved_api}")
    state.setdefault("pending_jobs", [])
    state.setdefault("uncertain_jobs", [])
    state["index_path"] = str(index_path)
    state["api_url"] = api_url
    return state


def _fetch_active_job_ids(api_url: str) -> set[str]:
    active_ids: set[str] = set()
    page = 1
    while True:
        data = _request_json(api_url, "GET", f"/jobs?status_group=active&page={page}&page_size=100")
        for row in data.get("items") or []:
            if row.get("id"):
                active_ids.add(str(row["id"]))
        total_pages = int(data.get("total_pages") or 1)
        if page >= total_pages:
            break
        page += 1
    return active_ids


def _poll_jobs(
    api_url: str, index_path: Path, state_path: Path, state: dict, *,
    timeout: float, poll_interval: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + max(1.0, float(timeout))
    succeeded = []
    failed = []
    poll_errors = 0
    while state["pending_jobs"] and time.monotonic() < deadline:
        try:
            active = _fetch_active_job_ids(api_url)
            for entry in list(state["pending_jobs"]):
                if entry["job_id"] in active:
                    continue
                job = _request_json(api_url, "GET", f"/jobs/{entry['job_id']}")
                status = str(job.get("status") or "")
                if status not in TERMINAL_STATUSES:
                    continue
                receipt = _extract_wp_receipt(job)
                has_receipt = _has_published_receipt(receipt)
                uncertain = bool(receipt["uncertain_deliveries"]) or not has_receipt
                if has_receipt:
                    _merge_publication_into_index(index_path, entry, {
                        "pipeline_id": entry["pipeline_id"], "pipeline": entry["pipeline_name"],
                        "language": entry["language"], "language_code": entry["code"],
                        "post_id": receipt["post_id"], "url": receipt["url"],
                        "status": receipt["wp_status"] or "unknown",
                        "warnings": receipt["warnings"], "needs_verification": uncertain,
                    })
                result = {
                    "id": entry["item_id"], "code": entry["code"], "job_id": entry["job_id"],
                    "status": status, "failed_step": receipt["failed_step"],
                    "error": _extract_job_error(job), "wp_url": receipt["url"],
                    "uncertain_deliveries": receipt["uncertain_deliveries"],
                }
                if uncertain:
                    state["uncertain_jobs"].append({**entry, **result, "reason": "Verify existing delivery"})
                if status == "success" and not uncertain:
                    succeeded.append(result)
                else:
                    failed.append(result)
                state["pending_jobs"].remove(entry)
                atomic_write_json(state_path, state)
            poll_errors = 0
        except ApiError:
            poll_errors += 1
            if poll_errors >= 5:
                raise
        if state["pending_jobs"] and time.monotonic() < deadline:
            time.sleep(min(max(0.0, poll_interval), max(0.0, deadline - time.monotonic())))
    return {"succeeded": len(succeeded), "failed": failed, "timed_out": state["pending_jobs"]}


def cmd_pipelines(api_url: str) -> int:
    rows = _request_json(api_url, "GET", "/pipelines")
    items = []
    for p in rows or []:
        if not p.get("is_active", True):
            continue
        sa = p.get("step_accounts") or {}
        items.append({
            "id": p.get("id"),
            "name": p.get("name"),
            "language": p.get("language"),
            "code": _lang_code_for_pipeline(p),
            "type": p.get("type"),
            "has_ai": bool(sa.get("ai")),
            "has_wp": bool(sa.get("wp")),
        })
    print(json.dumps({"ok": True, "count": len(items), "pipelines": items}, ensure_ascii=False, indent=2))
    return 0


def _plan_submissions(args, items: list, pipelines: list, state: dict) -> dict:
    requested = [token for token in args.pipelines.split(",") if token.strip()]
    allowed_ids = {str(p["id"]) for _, p in resolve_pipelines(pipelines, requested)} if requested else None
    wanted_ids = {x.strip() for x in args.ids.split(",") if x.strip()}
    pending_pairs = {_pair(entry) for entry in state["pending_jobs"]}
    uncertain_pairs = {_pair(entry) for entry in state["uncertain_jobs"]}
    jobs, blocked = [], []
    skipped = 0
    seen = set()
    defaults = None
    for item in items:
        item_id = str(item.get("id") or "")
        link = str(item.get("link") or "").strip()
        if not link or (wanted_ids and item_id not in wanted_ids):
            continue
        if not item_id:
            raise ApiError("Each story with a source link needs an ID")
        tokens = item.get("pipelines") or []
        if tokens:
            if not isinstance(tokens, list) or not all(isinstance(token, str) for token in tokens):
                raise ApiError(f"Invalid pipelines list for story {item_id}")
            scoped = resolve_pipelines(pipelines, tokens)
        else:
            if defaults is None:
                defaults = _page_targets(pipelines, allowed_ids)
            scoped = defaults

        targets = []
        for code, pipeline in scoped:
            name = str(pipeline.get("name") or "")
            targets.append({
                "item_id": item_id, "link": link, "code": code,
                "pipeline_id": pipeline["id"], "pipeline_name": name,
                "language": pipeline.get("language", ""),
                "unique_name": sum(
                    str(p.get("name") or "").strip().casefold() == name.strip().casefold()
                    for p in pipelines
                ) == 1,
                "unique_code": sum(_lang_code_for_pipeline(p) == code for p in pipelines) == 1,
            })
        expected = [
            {key: target[key] for key in ("pipeline_id", "pipeline_name", "code", "unique_name", "unique_code")}
            for target in targets
        ] if tokens or allowed_ids is None else None
        published = item.get("published") or {}
        if not isinstance(published, dict):
            raise ApiError(f"Invalid published field for story {item_id}")
        for target in targets:
            pair = _pair(target)
            if pair in seen or (allowed_ids is not None and pair[1] not in allowed_ids):
                continue
            seen.add(pair)
            if pair in pending_pairs:
                continue
            existing = _target_receipt(published, target)
            if existing.get("needs_verification") or existing.get("status") == "needs_verification":
                blocked.append({**target, "reason": "Verify existing delivery before retrying"})
                continue
            if _has_published_receipt(existing):
                skipped += 1
                continue
            code = target["code"]
            legacy = published.get(code)
            ambiguous_legacy = False
            if _has_published_receipt(legacy) and not legacy.get("pipeline_id"):
                legacy_name = str(legacy.get("pipeline") or "").strip().casefold()
                language_matches = [p for p in pipelines if _lang_code_for_pipeline(p) == code]
                named = [
                    p for p in language_matches
                    if str(p.get("name") or "").strip().casefold() == legacy_name
                ]
                known_other = bool(legacy_name) and len(named) == 1 and str(named[0]["id"]) != pair[1]
                ambiguous_legacy = not known_other
            legacy_uncertain = (
                isinstance(legacy, dict) and not legacy.get("pipeline_id")
                and legacy.get("status") == "needs_verification"
            )
            if pair in uncertain_pairs or legacy_uncertain or ambiguous_legacy:
                blocked.append({**target, "reason": "Verify existing delivery before retrying"})
                continue
            jobs.append({**target, "expected_targets": expected})
    return {"jobs": jobs, "blocked": blocked, "skipped": skipped}


def _submit_jobs(args, jobs: list, state_path: Path, state: dict) -> tuple[int, list]:
    submitted = 0
    errors = []
    for entry in jobs:
        marker = {**entry, "reason": "Submission did not return a verified job ID"}
        state["uncertain_jobs"].append(marker)
        atomic_write_json(state_path, state)
        try:
            response = _request_json(args.api_url, "POST", "/article-workflows/run", {
                "pipeline_id": entry["pipeline_id"], "source_url": entry["link"], "mode": args.mode,
            })
            job_id = response.get("job_id") if isinstance(response, dict) else None
            if not job_id:
                raise ApiError("Missing job ID in submit response")
        except ApiError as exc:
            errors.append({**entry, "error": str(exc)})
            marker["reason"] = str(exc)
            if exc.status_code in (400, 401, 403, 404, 405, 422):
                state["uncertain_jobs"].remove(marker)
        else:
            state["uncertain_jobs"].remove(marker)
            state["pending_jobs"].append({**entry, "job_id": str(job_id)})
            submitted += 1
        atomic_write_json(state_path, state)
    return submitted, errors


def _batch_result(args, index_path: Path, state_path: Path, state: dict, **summary) -> int:
    result = {"succeeded": 0, "failed": [], "timed_out": []}
    if args.wait and state["pending_jobs"]:
        result = _poll_jobs(
            args.api_url, index_path, state_path, state,
            timeout=args.timeout, poll_interval=args.poll_interval,
        )
    ok = not (
        result["failed"] or result["timed_out"] or state["uncertain_jobs"]
        or summary.get("submit_errors") or summary.get("blocked")
    )
    print(json.dumps({
        "ok": ok, **summary, **result,
        "pending_jobs": state["pending_jobs"], "needs_verification": state["uncertain_jobs"],
        "state_file": str(state_path) if state_path.exists() else None,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def cmd_run_index(args: argparse.Namespace) -> int:
    index_path = Path(args.index_path).expanduser().resolve()
    if not index_path.is_file():
        raise ApiError(f"Index file not found: {index_path}")
    state_path = index_path.parent / ".story-autogen-batch.state.json"

    def plan(state):
        items = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ApiError("index.json must be a JSON list of story items")
        pipelines = _request_json(args.api_url, "GET", "/pipelines")
        return _plan_submissions(args, items, pipelines, state)

    if args.dry_run:
        state = _load_state(state_path, index_path, args.api_url)
        preview = plan(state)
        ok = not (preview["blocked"] or state["uncertain_jobs"])
        print(json.dumps({
            "ok": ok, "dry_run": True, **preview, "pending": len(preview["jobs"]),
            "pending_jobs": state["pending_jobs"], "needs_verification": state["uncertain_jobs"],
        }, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    with _state_lock(state_path):
        state = _load_state(state_path, index_path, args.api_url)
        preview = plan(state)
        submitted, errors = _submit_jobs(args, preview["jobs"], state_path, state)
        return _batch_result(
            args, index_path, state_path, state, skipped=preview["skipped"],
            blocked=preview["blocked"], submitted=submitted, submit_errors=errors,
        )


def cmd_resume(args: argparse.Namespace) -> int:
    state_path = Path(args.state_path).expanduser().resolve()
    if not state_path.is_file():
        raise ApiError(f"State file not found: {state_path}")
    with _state_lock(state_path):
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        index_path = Path(saved["index_path"]).expanduser().resolve()
        state = _load_state(state_path, index_path, args.api_url)
        args.wait = True
        return _batch_result(args, index_path, state_path, state, resumed=len(state["pending_jobs"]))


def cmd_reconcile(args: argparse.Namespace) -> int:
    state_path = Path(args.state_path).expanduser().resolve()
    if not state_path.is_file():
        raise ApiError(f"State file not found: {state_path}")
    with _state_lock(state_path):
        state = json.loads(state_path.read_text(encoding="utf-8"))
        pair = (args.story_id, args.pipeline_id)
        matches = [entry for entry in state.get("uncertain_jobs", []) if _pair(entry) == pair]
        if len(matches) != 1 or any(_pair(entry) == pair for entry in state["pending_jobs"]):
            raise ApiError("Expected one unresolved delivery with no pending job for this story and pipeline")
        entry = matches[0]
        if args.receipt:
            receipt = json.loads(Path(args.receipt).expanduser().read_text(encoding="utf-8"))
            if not _has_published_receipt(receipt) or not receipt.get("status"):
                raise ApiError("The verified receipt needs a post_id or URL, plus the actual WordPress status")
            _merge_publication_into_index(Path(state["index_path"]), entry, {
                "pipeline_id": entry["pipeline_id"], "pipeline": entry["pipeline_name"],
                "language": entry["language"], "language_code": entry["code"],
                "post_id": receipt.get("post_id"), "url": receipt.get("url"),
                "status": receipt["status"], "warnings": receipt.get("warnings", []),
            })
        state["uncertain_jobs"].remove(entry)
        atomic_write_json(state_path, state)
    print(json.dumps({"ok": True, "id": args.story_id, "pipeline_id": args.pipeline_id}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Batch-run daily/index.json via Story Autogen API.")
    parser.add_argument(
        "--api-url",
        default=os.getenv("STORY_AUTOGEN_API_URL", "http://127.0.0.1:8000"),
        help="Story Autogen FastAPI base URL",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("pipelines", help="List active pipelines from Story Autogen")

    run_p = sub.add_parser("run-index", help="Submit pending items from daily/index.json")
    run_p.add_argument("index_path", help="Path to daily/YYYY-MM-DD/index.json")
    run_p.add_argument("--pipelines", default="", help="Comma-separated pipeline codes, names, or IDs")
    run_p.add_argument("--ids", default="", help="Comma-separated story IDs (e.g. 001,002)")
    run_p.add_argument("--mode", choices=("v1", "v2"), default="v1")
    run_p.add_argument("--wait", action="store_true", help="Wait for all submitted jobs and update index.json")
    run_p.add_argument("--timeout", type=float, default=1800.0, help="Max wait seconds when --wait is set")
    run_p.add_argument("--poll-interval", type=float, default=3.0, help="Poll interval seconds")
    run_p.add_argument("--dry-run", action="store_true", help="Preview pending jobs without submitting")

    res_p = sub.add_parser("resume", help="Resume polling a previously saved state file")
    res_p.add_argument("state_path", help="Path to .story-autogen-batch.state.json")
    res_p.add_argument("--wait", action="store_true", help="Wait for remaining jobs")
    res_p.add_argument("--timeout", type=float, default=1800.0)
    res_p.add_argument("--poll-interval", type=float, default=3.0)

    fix_p = sub.add_parser("reconcile", help="Record the outcome of a manual delivery check")
    fix_p.add_argument("state_path")
    fix_p.add_argument("story_id")
    fix_p.add_argument("pipeline_id")
    outcome = fix_p.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--receipt", help="JSON receipt with WordPress status and an ID or URL")
    outcome.add_argument("--confirmed-absent", action="store_true", help="Confirmed no job or WP post can still deliver")

    args = parser.parse_args()
    try:
        if args.command == "pipelines":
            return cmd_pipelines(args.api_url)
        if args.command == "run-index":
            return cmd_run_index(args)
        if args.command == "resume":
            return cmd_resume(args)
        if args.command == "reconcile":
            return cmd_reconcile(args)
    except (ApiError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
