import asyncio
import json

import httpx
from mcp.server.mcpserver import MCPServer

from mcp_server.client import StoryAutogenClient
from mcp_server.config import McpConfig
from mcp_server.tools.studio import register_studio_tools
from mcp_server.waiter import TIMEOUT_HINT


def _call_tool(mcp: MCPServer, name: str, args: dict | None = None) -> dict:
    res = asyncio.run(mcp.call_tool(name, args or {}))
    if hasattr(res, "structured_content"):
        structured = res.structured_content
        if isinstance(structured, dict):
            if "result" in structured and len(structured) == 1:
                return structured["result"]
            return structured
        if res.content:
            return json.loads(res.content[0].text)
        return {}
    if isinstance(res, tuple) and len(res) == 2:
        _, structured = res
        if isinstance(structured, dict) and "result" in structured and len(structured) == 1:
            return structured["result"]
        return structured
    raise TypeError(f"Unexpected call_tool return value: {res!r}")


def _build_mcp(handler) -> MCPServer:
    cfg = McpConfig(api_url="http://test.local", http_timeout=5.0, wait_timeout=5.0, poll_interval=0.01)
    client = StoryAutogenClient(cfg, transport=httpx.MockTransport(handler))
    mcp = MCPServer("test")
    register_studio_tools(mcp, client)
    return mcp


def test_studio_lifecycle_tools_and_token_compactness():
    seen_request_ids = []
    run_polls = 0
    long_body = " ".join(["narrative"] * 2500)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal run_polls
        if request.method == "POST" and request.url.path == "/api/story-studio/runs":
            body = json.loads(request.content)
            seen_request_ids.append(body["request_id"])
            return httpx.Response(202, json={"id": "r1", "status": "queued", "step": "queued", "draft_version": 0})
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r1":
            run_polls += 1
            status = "running" if run_polls == 1 else "awaiting_review"
            return httpx.Response(200, json={
                "id": "r1",
                "status": status,
                "step": "review",
                "draft_version": 1,
                "usage": {"calls": 2, "input_tokens": 500, "output_tokens": 1200},
                "revisions": [
                    {
                        "version": 1,
                        "content": {
                            "title": "Hidden Truth",
                            "hook": "She opened the door.",
                            "part_1": "She opened the door. Inside waited a letter.",
                            "part_2": long_body,
                            "story": f"She opened the door. Inside waited a letter.\n\n{long_body}",
                        },
                    }
                ],
            })
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/finalize":
            return httpx.Response(200, json={"id": "r1", "status": "finalized", "step": "finalized", "draft_version": 1})
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/distribution":
            return httpx.Response(202, json={
                "run_id": "r1",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Hidden Truth",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1", "content": {"story": long_body}, "progress": {"source_words": 2500, "output_words": 2400}}],
                "deliveries": [{"id": "d1", "translation_id": "tr1", "pipeline_id": "p1", "pipeline_name": "CZ", "language": "Czech", "status": "published", "wp_post_id": 9, "wp_url": "https://cz.example/9"}],
            })
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r1/distribution":
            return httpx.Response(200, json={
                "run_id": "r1",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Hidden Truth",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1", "content": {"story": long_body}, "progress": {"source_words": 2500, "output_words": 2400}}],
                "deliveries": [{"id": "d1", "translation_id": "tr1", "pipeline_id": "p1", "pipeline_name": "CZ", "language": "Czech", "status": "published", "wp_post_id": 9, "wp_url": "https://cz.example/9"}],
            })
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    started = _call_tool(mcp, "studio_start_run", {"brief": "Family secret", "wait": True, "timeout_seconds": 5})
    assert started["ok"] is True
    assert started["status"] == "awaiting_review"
    assert started["hook"] == "She opened the door."
    assert long_body not in json.dumps(started)
    assert seen_request_ids[0].startswith("mcp-")

    sec = _call_tool(mcp, "studio_read_content", {"run_id": "r1", "section": "part1"})
    assert sec["content"] == "She opened the door. Inside waited a letter."

    fin = _call_tool(mcp, "studio_update_run", {"run_id": "r1", "draft_version": 1, "action": "finalize"})
    assert fin["ok"] is True

    dist = _call_tool(mcp, "studio_distribute", {
        "run_id": "r1",
        "draft_version": 1,
        "pipeline_ids": ["p1"],
        "translation_account_id": "a1",
        "wait": True,
        "timeout_seconds": 5,
    })
    assert dist["ok"] is True
    assert dist["deliveries"][0]["post_url"] == "https://cz.example/9"
    assert long_body not in json.dumps(dist)


def test_studio_manage_rejects_invalid_combination():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Should not make HTTP call for invalid action")

    mcp = _build_mcp(handler)
    res = _call_tool(mcp, "studio_manage", {
        "target_type": "run",
        "target_id": "r1",
        "action": "publish",
    })
    assert res["ok"] is False
    assert res["error_code"] == "invalid_action"


def test_studio_list_get_update_and_distribution_tools():
    seen_calls: list[tuple[str, str, dict | None]] = []
    revise_polls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal revise_polls
        body = json.loads(request.content) if request.content else None
        seen_calls.append((request.method, request.url.path, body))

        if request.method == "GET" and request.url.path == "/api/story-studio/runs":
            assert dict(request.url.params) == {"page": "1"}
            return httpx.Response(200, json=[
                {"id": "r1", "status": "awaiting_review", "step": "review", "draft_version": 1, "payload": {"brief": "Secret diary"}},
            ])
        if request.method == "POST" and request.url.path == "/api/story-studio/runs":
            return httpx.Response(202, json={"id": "r2", "status": "queued", "step": "queued", "draft_version": 0, "payload": {"brief": "Quick"}})
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r-active":
            return httpx.Response(200, json={"id": "r-active", "status": "running", "step": "writing", "draft_version": 0})
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/hook":
            return httpx.Response(200, json={"id": "r1", "status": "awaiting_review", "draft_version": 1})
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/reviews":
            if body and body.get("decision") == "revise":
                return httpx.Response(202, json={"id": "r1", "status": "revising", "draft_version": 1})
            return httpx.Response(200, json={"id": "r1", "status": "approved", "draft_version": 2})
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r1":
            revise_polls += 1
            status = "revising" if revise_polls == 1 else "awaiting_review"
            return httpx.Response(200, json={"id": "r1", "status": status, "step": "review", "draft_version": 2})
        if request.method == "POST" and request.url.path == "/api/story-studio/runs/r1/distribution":
            return httpx.Response(202, json={
                "run_id": "r1",
                "draft_version": 2,
                "latest_version": 2,
                "source_title": "Title",
                "translations": [{"id": "tr1", "language": "czech", "status": "queued", "model": "m1"}],
                "deliveries": [],
            })
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r1/distribution":
            assert dict(request.url.params) == {"draft_version": "2"}
            return httpx.Response(200, json={
                "run_id": "r1",
                "draft_version": 2,
                "latest_version": 2,
                "source_title": "Title",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1"}],
                "deliveries": [{"id": "d1", "translation_id": "tr1", "pipeline_id": "p1", "pipeline_name": "CZ", "language": "Czech", "status": "publish_unknown"}],
            })
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r-dist-wait/distribution":
            return httpx.Response(200, json={
                "run_id": "r-dist-wait",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Wait",
                "translations": [{"id": "tr2", "language": "polish", "status": "waiting_translation", "model": "m1"}],
                "deliveries": [],
            })
        return httpx.Response(503, json={"detail": "Worker offline"})

    mcp = _build_mcp(handler)

    listed = _call_tool(mcp, "studio_list_runs", {"page": 0})
    assert listed["ok"] is True
    assert listed["page"] == 1
    assert listed["count"] == 1
    assert listed["runs"][0]["run_id"] == "r1"

    no_wait_start = _call_tool(mcp, "studio_start_run", {"brief": "Quick", "wait": False, "request_id": "custom-1"})
    assert no_wait_start["ok"] is True
    assert no_wait_start["run_id"] == "r2"
    assert seen_calls[-1][2]["request_id"] == "custom-1"

    timed_out_run = _call_tool(mcp, "studio_get_run", {"run_id": "r-active", "wait": True, "timeout_seconds": 0})
    assert timed_out_run["ok"] is True
    assert timed_out_run["timed_out"] is True
    assert timed_out_run["hint"] == TIMEOUT_HINT

    saved_hook = _call_tool(mcp, "studio_update_run", {"run_id": "r1", "draft_version": 1, "action": "save_hook", "text": "New hook"})
    assert saved_hook == {"ok": True, "run_id": "r1", "status": "awaiting_review", "draft_version": 1}

    revised = _call_tool(mcp, "studio_update_run", {
        "run_id": "r1",
        "draft_version": 1,
        "action": "revise",
        "text": "Tighten ending",
        "wait": True,
        "timeout_seconds": 5,
    })
    assert revised["ok"] is True
    assert revised["status"] == "awaiting_review"
    assert revised["draft_version"] == 2

    approved = _call_tool(mcp, "studio_update_run", {"run_id": "r1", "draft_version": 2, "action": "approve"})
    assert approved == {"ok": True, "run_id": "r1", "status": "approved", "draft_version": 2}

    dist_nowait = _call_tool(mcp, "studio_distribute", {
        "run_id": "r1",
        "draft_version": 2,
        "pipeline_ids": ["p1"],
        "translation_account_id": "a1",
        "wait": False,
    })
    assert dist_nowait["ok"] is True
    assert dist_nowait["translations"][0]["status"] == "queued"

    dist_get = _call_tool(mcp, "studio_get_distribution", {"run_id": "r1", "draft_version": 2})
    assert dist_get["ok"] is True
    assert dist_get["deliveries"][0]["needs_reconciliation"] is True

    dist_timeout = _call_tool(mcp, "studio_get_distribution", {
        "run_id": "r-dist-wait",
        "draft_version": 1,
        "wait": True,
        "timeout_seconds": 0,
    })
    assert dist_timeout["ok"] is True
    assert dist_timeout["timed_out"] is True
    assert dist_timeout["hint"] == TIMEOUT_HINT

    offline = _call_tool(mcp, "studio_get_run", {"run_id": "r-offline"})
    assert offline == {"ok": False, "error_code": "studio_worker_offline", "message": "Worker offline"}


def test_studio_manage_valid_routes_and_distribution_validation():
    seen_paths: list[tuple[str, dict]] = []
    long_brief = "brief-chunk " * 1000

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_paths.append((request.url.path, body))
        if request.url.path == "/api/story-studio/runs/r1/retry":
            return httpx.Response(200, json={
                "id": "r1",
                "status": "queued",
                "step": "queued",
                "draft_version": 1,
                "payload": {"brief": long_brief},
                "error": None,
                "created_at": "2026-12-28T00:00:00Z",
            })
        return httpx.Response(200, json={"status": "ok"})

    mcp = _build_mcp(handler)

    missing_version = _call_tool(mcp, "studio_manage", {
        "target_type": "distribution",
        "target_id": "r1",
        "action": "cancel",
    })
    assert missing_version["ok"] is False
    assert missing_version["error_code"] == "bad_request"
    assert seen_paths == []

    valid_cases = [
        ("run", "r1", "retry", None, "/api/story-studio/runs/r1/retry"),
        ("distribution", "r1", "cancel", 2, "/api/story-studio/runs/r1/distribution/cancel"),
        ("translation", "tr1", "cancel", None, "/api/story-studio/translations/tr1/cancel"),
        ("translation", "tr1", "retry", None, "/api/story-studio/translations/tr1/retry"),
        ("delivery", "d1", "cancel", None, "/api/story-studio/deliveries/d1/cancel"),
        ("delivery", "d1", "publish", None, "/api/story-studio/deliveries/d1/publish"),
        ("delivery", "d1", "update", None, "/api/story-studio/deliveries/d1/update"),
    ]
    for target_type, target_id, action, draft_version, expected_path in valid_cases:
        args = {"target_type": target_type, "target_id": target_id, "action": action, "request_id": "req-9"}
        if draft_version is not None:
            args["draft_version"] = draft_version
        res = _call_tool(mcp, "studio_manage", args)
        assert res["ok"] is True
        if target_type == "run":
            assert res["result"]["run_id"] == "r1"
            assert res["result"]["status"] == "queued"
            assert len(res["result"]["brief_preview"]) <= 123
            assert long_brief not in json.dumps(res)
        else:
            assert res["result"] == {"status": "ok"}
        assert seen_paths[-1][0] == expected_path
        assert seen_paths[-1][1]["request_id"] == "req-9"


def test_studio_distribution_waits_while_translating():
    polls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal polls
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r-tr/distribution":
            polls += 1
            status = "translating" if polls == 1 else "ready"
            return httpx.Response(200, json={
                "run_id": "r-tr",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Story",
                "translations": [{"id": "tr1", "language": "czech", "status": status, "model": "m1"}],
                "deliveries": [],
            })
        return httpx.Response(404)

    mcp = _build_mcp(handler)
    res = _call_tool(mcp, "studio_get_distribution", {
        "run_id": "r-tr",
        "draft_version": 1,
        "wait": True,
        "timeout_seconds": 5,
    })
    assert polls == 2
    assert res["ok"] is True
    assert res["timed_out"] is False
    assert res["translations"][0]["status"] == "ready"


def test_studio_distribution_ready_auto_publish_keeps_polling_vs_manual_stops():
    auto_polls = 0
    manual_polls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal auto_polls, manual_polls
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r-auto/distribution":
            auto_polls += 1
            if auto_polls == 1:
                dl_status = "ready"
            else:
                dl_status = "published"
            return httpx.Response(200, json={
                "run_id": "r-auto",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Story",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1"}],
                "deliveries": [{
                    "id": "d1",
                    "translation_id": "tr1",
                    "pipeline_id": "p1",
                    "pipeline_name": "CZ",
                    "language": "Czech",
                    "status": dl_status,
                    "auto_publish": True,
                    "wp_post_id": 12 if dl_status == "published" else None,
                    "wp_url": "https://cz.example/12" if dl_status == "published" else None,
                }],
            })
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r-manual/distribution":
            manual_polls += 1
            return httpx.Response(200, json={
                "run_id": "r-manual",
                "draft_version": 1,
                "latest_version": 1,
                "source_title": "Story",
                "translations": [{"id": "tr1", "language": "czech", "status": "ready", "model": "m1"}],
                "deliveries": [{
                    "id": "d2",
                    "translation_id": "tr1",
                    "pipeline_id": "p1",
                    "pipeline_name": "CZ",
                    "language": "Czech",
                    "status": "ready",
                    "auto_publish": False,
                }],
            })
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    auto_res = _call_tool(mcp, "studio_get_distribution", {
        "run_id": "r-auto",
        "draft_version": 1,
        "wait": True,
        "timeout_seconds": 5,
    })
    assert auto_polls == 2
    assert auto_res["ok"] is True
    assert auto_res["timed_out"] is False
    assert auto_res["deliveries"][0]["status"] == "published"

    manual_res = _call_tool(mcp, "studio_get_distribution", {
        "run_id": "r-manual",
        "draft_version": 1,
        "wait": True,
        "timeout_seconds": 5,
    })
    assert manual_polls == 1
    assert manual_res["ok"] is True
    assert manual_res["timed_out"] is False
    assert manual_res["deliveries"][0]["status"] == "ready"


def test_studio_wait_uses_config_wait_timeout_and_guards_missing_run_id():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/api/story-studio/runs/r-slow":
            return httpx.Response(200, json={"id": "r-slow", "status": "running", "step": "writing", "draft_version": 0})
        if request.method == "POST" and request.url.path == "/api/story-studio/runs":
            return httpx.Response(200, text="<html>ok</html>", headers={"content-type": "text/html"})
        return httpx.Response(404)

    cfg = McpConfig(api_url="http://test.local", http_timeout=5.0, wait_timeout=0.0, poll_interval=0.01)
    client = StoryAutogenClient(cfg, transport=httpx.MockTransport(handler))
    mcp = MCPServer("test")
    register_studio_tools(mcp, client)

    timed_out = _call_tool(mcp, "studio_get_run", {"run_id": "r-slow", "wait": True})
    assert timed_out["ok"] is True
    assert timed_out["timed_out"] is True
    assert timed_out["hint"] == TIMEOUT_HINT

    missing_id = _call_tool(mcp, "studio_start_run", {"brief": "Test", "wait": True})
    assert missing_id["ok"] is False
    assert missing_id["error_code"] == "upstream_error"
    assert "run id" in missing_id["message"]
