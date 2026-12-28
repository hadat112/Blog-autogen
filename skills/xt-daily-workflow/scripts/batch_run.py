#!/usr/bin/env python3
"""Batch runner for daily/YYYY-MM-DD/index.json using local Story Autogen HTTP API."""
from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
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

TERMINAL_STATUSES = {"success", "failed", "cancelled"}


class ApiError(RuntimeError):
    pass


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
            msg = parsed.get("message") or parsed.get("detail") or body
        except ValueError:
            msg = body or exc.reason
        raise ApiError(f"HTTP {exc.code} on {path}: {msg}") from exc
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
    all_pipelines: list[dict[str, Any]],
    requested: list[str] | None,
) -> list[tuple[str, dict[str, Any]]]:
    active = [p for p in all_pipelines if p.get("is_active", True)]
    if not requested:
        selected: list[tuple[str, dict[str, Any]]] = []
        seen_codes: dict[str, str] = {}
        for p in active:
            if not _is_eligible_default(p):
                continue
            code = _lang_code_for_pipeline(p)
            if code in seen_codes:
                raise ApiError(
                    f"Ambiguous active pipelines for language '{code}': "
                    f"'{seen_codes[code]}' and '{p.get('name')}'. "
                    "Pass --pipelines with explicit pipeline names or IDs."
                )
            seen_codes[code] = str(p.get("name") or p.get("id"))
            selected.append((code, p))
        return selected

    by_id = {str(p.get("id") or ""): p for p in active}
    by_name = {str(p.get("name") or "").strip().casefold(): p for p in active}
    selected = []
    seen_ids: set[str] = set()
    for token in requested:
        key = token.strip()
        if not key:
            continue
        low = key.casefold()
        match = by_id.get(key) or by_name.get(low)
        if not match:
            aliases = LANG_ALIASES.get(low, (low,))
            candidates = [
                p for p in active
                if str(p.get("language") or "").strip().casefold() in aliases
                or str(p.get("name") or "").strip().casefold() in aliases
            ]
            if len(candidates) > 1:
                names = ", ".join(f"{c.get('name')} ({c.get('id')})" for c in candidates)
                raise ApiError(f"Ambiguous pipeline '{token}'; matches: {names}. Specify exact name or ID.")
            if len(candidates) == 1:
                match = candidates[0]
        if not match:
            raise ApiError(f"Active pipeline not found for '{token}'")
        pid = str(match["id"])
        if pid not in seen_ids:
            seen_ids.add(pid)
            code = low if low in LANG_ALIASES else _lang_code_for_pipeline(match)
            selected.append((code, match))
    return selected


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
        "wp_status": str(outputs.get("wp_status") or "publish"),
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


def _merge_publication_into_index(
    index_path: Path,
    item_id: str,
    code: str,
    receipt_record: dict[str, Any],
    expected_codes: list[str] | None,
) -> None:
    items = json.loads(index_path.read_text(encoding="utf-8"))
    for item in items:
        if str(item.get("id") or "") != item_id:
            continue
        if not isinstance(item.get("published"), dict):
            item["published"] = {}
        item["published"][code] = receipt_record
        if expected_codes and all(_has_published_receipt(item["published"].get(c)) for c in expected_codes):
            item["status"] = "done"
        else:
            item["status"] = "partial"
        break
    atomic_write_json(index_path, items)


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
    api_url: str,
    index_path: Path,
    state_path: Path,
    entries: list[dict[str, Any]],
    *,
    timeout: float,
    poll_interval: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + max(1.0, float(timeout))
    remaining = list(entries)
    succeeded: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    poll_errors = 0

    while remaining and time.monotonic() < deadline:
        try:
            active_ids = _fetch_active_job_ids(api_url)
            poll_errors = 0
        except ApiError:
            poll_errors += 1
            if poll_errors >= 5:
                raise
            time.sleep(min(poll_interval, max(0.1, deadline - time.monotonic())))
            continue

        still_running: list[dict[str, Any]] = []
        for entry in remaining:
            if entry["job_id"] in active_ids:
                still_running.append(entry)
                continue

            job = _request_json(api_url, "GET", f"/jobs/{entry['job_id']}")
            status = str(job.get("status") or "")
            if status not in TERMINAL_STATUSES:
                still_running.append(entry)
                continue

            receipt = _extract_wp_receipt(job)
            if status == "success" or receipt["url"] or receipt["post_id"]:
                record = {
                    "pipeline": entry["pipeline_name"],
                    "language": entry["language"],
                    "post_id": receipt["post_id"],
                    "url": receipt["url"],
                    "status": receipt["wp_status"],
                    "warnings": receipt["warnings"],
                }
                _merge_publication_into_index(
                    index_path,
                    entry["item_id"],
                    entry["code"],
                    record,
                    entry.get("expected_codes"),
                )
            if status == "success":
                succeeded.append({
                    "id": entry["item_id"],
                    "code": entry["code"],
                    "job_id": entry["job_id"],
                    "url": receipt["url"],
                    "uncertain_deliveries": receipt["uncertain_deliveries"],
                })
            else:
                failed.append({
                    "id": entry["item_id"],
                    "code": entry["code"],
                    "job_id": entry["job_id"],
                    "status": status,
                    "failed_step": receipt["failed_step"],
                    "error": _extract_job_error(job),
                    "wp_url": receipt["url"],
                    "uncertain_deliveries": receipt["uncertain_deliveries"],
                })

        remaining = still_running
        atomic_write_json(state_path, {
            "index_path": str(index_path),
            "pending_jobs": remaining,
        })
        if remaining and time.monotonic() < deadline:
            time.sleep(min(poll_interval, max(0.1, deadline - time.monotonic())))

    return {
        "succeeded": succeeded,
        "failed": failed,
        "timed_out": [{"id": j["item_id"], "code": j["code"], "job_id": j["job_id"]} for j in remaining],
    }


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


def cmd_run_index(args: argparse.Namespace) -> int:
    index_path = Path(args.index_path).expanduser().resolve()
    if not index_path.is_file():
        raise ApiError(f"Index file not found: {index_path}")

    items = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ApiError("index.json must be a JSON list of story items")

    all_pipelines = _request_json(args.api_url, "GET", "/pipelines")
    requested_tokens = [x.strip() for x in args.pipelines.split(",") if x.strip()] if args.pipelines else None
    global_targets = resolve_pipelines(all_pipelines, requested_tokens) if requested_tokens else None
    wanted_ids = {x.strip() for x in args.ids.split(",") if x.strip()} if args.ids else None

    pending_submissions: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    skipped = 0

    for item in items:
        item_id = str(item.get("id") or "")
        if wanted_ids and item_id not in wanted_ids:
            continue
        link = str(item.get("link") or "").strip()
        if not link:
            continue

        item_tokens = item.get("pipelines") or None
        if global_targets is not None:
            targets = global_targets
            expected_codes = (
                [c for c, _ in resolve_pipelines(all_pipelines, item_tokens)]
                if item_tokens
                else None
            )
        else:
            targets = resolve_pipelines(all_pipelines, item_tokens)
            expected_codes = [c for c, _ in targets]

        published = item.get("published") if isinstance(item.get("published"), dict) else {}
        for code, pipeline in targets:
            if (item_id, code) in seen_pairs:
                continue
            seen_pairs.add((item_id, code))
            if _has_published_receipt(published.get(code)):
                skipped += 1
                continue
            pending_submissions.append({
                "item_id": item_id,
                "code": code,
                "pipeline_id": pipeline["id"],
                "pipeline_name": pipeline["name"],
                "language": pipeline["language"],
                "link": link,
                "expected_codes": expected_codes,
            })

    if args.dry_run:
        preview = [
            {"id": p["item_id"], "code": p["code"], "pipeline": p["pipeline_name"], "link": p["link"]}
            for p in pending_submissions
        ]
        print(json.dumps({"ok": True, "dry_run": True, "skipped": skipped, "pending": len(preview), "jobs": preview}, ensure_ascii=False, indent=2))
        return 0

    state_path = index_path.parent / ".story-autogen-batch.state.json"
    active_jobs: list[dict[str, Any]] = []
    submit_errors: list[dict[str, Any]] = []

    for sub in pending_submissions:
        try:
            created = _request_json(
                args.api_url,
                "POST",
                "/article-workflows/run",
                {
                    "pipeline_id": sub["pipeline_id"],
                    "source_url": sub["link"],
                    "mode": args.mode,
                },
            )
            active_jobs.append({**sub, "job_id": created["job_id"]})
            atomic_write_json(state_path, {"index_path": str(index_path), "pending_jobs": active_jobs})
        except ApiError as exc:
            submit_errors.append({
                "id": sub["item_id"],
                "code": sub["code"],
                "pipeline": sub["pipeline_name"],
                "error": str(exc),
            })

    if not args.wait or not active_jobs:
        print(json.dumps({
            "ok": len(submit_errors) == 0,
            "skipped": skipped,
            "submitted": len(active_jobs),
            "submit_errors": submit_errors,
            "state_file": str(state_path) if active_jobs else None,
            "job_ids": [{"id": j["item_id"], "code": j["code"], "job_id": j["job_id"]} for j in active_jobs],
        }, ensure_ascii=False, indent=2))
        return 0 if not submit_errors else 1

    res = _poll_jobs(
        args.api_url,
        index_path,
        state_path,
        active_jobs,
        timeout=args.timeout,
        poll_interval=args.poll_interval,
    )
    ok = not res["failed"] and not submit_errors and not res["timed_out"]
    print(json.dumps({
        "ok": ok,
        "skipped": skipped,
        "submitted": len(active_jobs),
        "succeeded": len(res["succeeded"]),
        "failed": res["failed"],
        "submit_errors": submit_errors,
        "timed_out": res["timed_out"],
        "state_file": str(state_path) if res["timed_out"] else None,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def cmd_resume(args: argparse.Namespace) -> int:
    state_path = Path(args.state_path).expanduser().resolve()
    if not state_path.is_file():
        raise ApiError(f"State file not found: {state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    index_path = Path(state["index_path"]).expanduser().resolve()
    pending = state.get("pending_jobs") or []
    res = _poll_jobs(
        args.api_url,
        index_path,
        state_path,
        pending,
        timeout=args.timeout,
        poll_interval=args.poll_interval,
    )
    ok = not res["failed"] and not res["timed_out"]
    print(json.dumps({
        "ok": ok,
        "resumed": len(pending),
        "succeeded": len(res["succeeded"]),
        "failed": res["failed"],
        "timed_out": res["timed_out"],
        "state_file": str(state_path) if res["timed_out"] else None,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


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

    args = parser.parse_args()
    try:
        if args.command == "pipelines":
            return cmd_pipelines(args.api_url)
        if args.command == "run-index":
            return cmd_run_index(args)
        if args.command == "resume":
            return cmd_resume(args)
    except ApiError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
