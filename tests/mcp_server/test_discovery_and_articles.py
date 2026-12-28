import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
from mcp.server.mcpserver import MCPServer

from mcp_server.client import StoryAutogenClient
from mcp_server.config import McpConfig
from mcp_server.tools.articles import register_article_tools
from mcp_server.tools.discovery import register_discovery_tools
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
    register_discovery_tools(mcp, client)
    register_article_tools(mcp, client)
    return mcp


def test_discovery_tools():
    now_iso = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/story-studio/status":
            return httpx.Response(200, json={
                "active_index_version": "idx-1",
                "library_sources": 42,
                "worker": {"heartbeat": now_iso},
            })
        if request.url.path == "/pipelines":
            return httpx.Response(200, json=[
                {"id": "p1", "name": "Czech Blog", "type": "article", "language": "Czech", "is_active": True, "step_accounts": {"ai": "a1", "wp": "w1"}},
                {"id": "p2", "name": "Polish Inactive", "type": "article", "language": "Polish", "is_active": False, "step_accounts": {}},
            ])
        if request.url.path == "/accounts":
            return httpx.Response(200, json=[
                {"id": "a1", "name": "DeepSeek", "type": "ai", "config": {"api_key": "secret", "text_model": "deepseek-chat"}},
                {"id": "w1", "name": "CZ WP", "type": "wp", "config": {"site_url": "https://cz.example", "app_password": "pw"}},
            ])
        if request.url.path == "/languages":
            return httpx.Response(200, json=[
                {"code": "cs", "display_name": "Czech", "is_active": True},
                {"code": "xx", "display_name": "Old", "is_active": False},
            ])
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    health = _call_tool(mcp, "health_check")
    assert health["ok"] is True
    assert health["studio_worker_ready"] is True
    assert health["active_index_version"] == "idx-1"
    assert health["library_sources"] == 42

    pipes = _call_tool(mcp, "list_pipelines", {"query": "czech"})
    assert pipes["count"] == 1
    assert pipes["pipelines"][0]["id"] == "p1"

    all_pipes = _call_tool(mcp, "list_pipelines", {"active_only": False, "language": "polish"})
    assert all_pipes["count"] == 1
    assert all_pipes["pipelines"][0]["id"] == "p2"

    accs = _call_tool(mcp, "list_accounts", {"account_type": "ai"})
    assert accs["count"] == 1
    assert "secret" not in json.dumps(accs)

    langs = _call_tool(mcp, "list_languages")
    assert langs["count"] == 1
    assert langs["languages"][0]["code"] == "cs"

    all_langs = _call_tool(mcp, "list_languages", {"active_only": False})
    assert all_langs["count"] == 2


def test_discovery_health_check_offline_and_stale_worker():
    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_mcp = _build_mcp(offline_handler)
    res = _call_tool(offline_mcp, "health_check")
    assert res["ok"] is False
    assert res["api_online"] is False
    assert res["error_code"] == "backend_offline"

    stale_iso = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()

    def stale_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/story-studio/status":
            return httpx.Response(200, json={"worker": {"heartbeat": stale_iso}})
        return httpx.Response(404)

    stale_mcp = _build_mcp(stale_handler)
    stale_res = _call_tool(stale_mcp, "health_check")
    assert stale_res["ok"] is True
    assert stale_res["api_online"] is True
    assert stale_res["studio_worker_ready"] is False


def test_article_run_url_with_wait_and_manage_job():
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.method == "POST" and request.url.path == "/article-workflows/run":
            return httpx.Response(200, json={"job_id": "j1", "draft_id": "d1", "status": "queued"})
        if request.method == "POST" and request.url.path == "/article-workflows/run-text":
            return httpx.Response(200, json={"job_id": "j2", "draft_id": "d2", "status": "queued"})
        if request.method == "GET" and request.url.path == "/jobs/j1":
            poll_count += 1
            status = "running" if poll_count == 1 else "success"
            return httpx.Response(200, json={
                "id": "j1",
                "status": status,
                "workflow_type": "article_v1",
                "pipeline_id": "p1",
                "pipeline_name": "Czech Blog",
                "progress": 100 if status == "success" else 50,
                "outputs": {"wordpress": {"url": "https://cz.example/post-1"}} if status == "success" else {},
            })
        if request.method == "POST" and request.url.path == "/jobs/j1/cancel":
            return httpx.Response(200, json={"status": "cancelled"})
        if request.method == "POST" and request.url.path == "/article-workflows/j1/retry":
            return httpx.Response(200, json={"job_id": "j3", "draft_id": "d1", "status": "queued"})
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    res = _call_tool(mcp, "article_run_url", {
        "pipeline_id": "p1",
        "source_url": "https://src.example/a",
        "wait": True,
        "timeout_seconds": 5,
    })
    assert res["ok"] is True
    assert res["status"] == "success"
    assert res["published_urls"] == {"wordpress": "https://cz.example/post-1"}
    assert res["timed_out"] is False

    text_res = _call_tool(mcp, "article_run_text", {
        "pipeline_id": "p1",
        "title": "Hello",
        "content": "Body text",
    })
    assert text_res["job_id"] == "j2"

    cancel_res = _call_tool(mcp, "article_manage_job", {"job_id": "j1", "action": "cancel"})
    assert cancel_res["ok"] is True
    assert cancel_res["result"] == {"status": "cancelled"}

    retry_res = _call_tool(mcp, "article_manage_job", {"job_id": "j1", "action": "retry"})
    assert retry_res["job_id"] == "j3"


def test_article_get_job_list_jobs_and_errors():
    captured_params: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/jobs/j-running":
            return httpx.Response(200, json={
                "id": "j-running",
                "status": "running",
                "workflow_type": "article_v2",
                "pipeline_id": "p1",
                "pipeline_name": "Czech Blog",
                "progress": 40,
                "logs": [
                    {"timestamp": "2026-12-28T00:00:01Z", "step_name": "fetch", "progress": 20, "detail": "step 1", "event": "step"},
                    {"timestamp": "2026-12-28T00:00:02Z", "step_name": "rewrite", "progress": 40, "detail": "step 2", "event": "step"},
                ],
            })
        if request.method == "GET" and request.url.path == "/jobs":
            captured_params.update(dict(request.url.params))
            return httpx.Response(200, json={
                "total": 2,
                "page": 1,
                "total_pages": 1,
                "items": [
                    {"id": "j-running", "status": "running", "workflow_type": "article_v2"},
                    {
                        "id": "j-failed",
                        "status": "failed",
                        "workflow_type": "article_v1",
                        "logs": [{"step_name": "publish", "detail": "WP 502"}],
                    },
                ],
            })
        if request.method == "GET" and request.url.path == "/jobs/missing":
            return httpx.Response(404, json={"detail": "Job not found"})
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    job = _call_tool(mcp, "article_get_job", {"job_id": "j-running", "include_logs": True})
    assert job["ok"] is True
    assert job["recent_logs"] == ["fetch: step 1", "rewrite: step 2"]

    timed_out_job = _call_tool(mcp, "article_get_job", {
        "job_id": "j-running",
        "wait": True,
        "timeout_seconds": 0,
    })
    assert timed_out_job["ok"] is True
    assert timed_out_job["timed_out"] is True
    assert timed_out_job["hint"] == TIMEOUT_HINT

    listed = _call_tool(mcp, "article_list_jobs", {
        "status_group": "history",
        "page": 0,
        "page_size": 100,
    })
    assert listed["ok"] is True
    assert listed["total"] == 2
    assert captured_params == {"status_group": "history", "page": "1", "page_size": "25"}
    failed_item = next(j for j in listed["jobs"] if j["job_id"] == "j-failed")
    assert "recent_logs" not in failed_item

    err = _call_tool(mcp, "article_get_job", {"job_id": "missing"})
    assert err == {"ok": False, "error_code": "not_found", "message": "Job not found"}


def test_article_wait_uses_config_wait_timeout_when_omitted():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/jobs/j-slow":
            return httpx.Response(200, json={"id": "j-slow", "status": "running", "progress": 10})
        return httpx.Response(404)

    cfg = McpConfig(api_url="http://test.local", http_timeout=5.0, wait_timeout=0.0, poll_interval=0.01)
    client = StoryAutogenClient(cfg, transport=httpx.MockTransport(handler))
    mcp = MCPServer("test")
    register_article_tools(mcp, client)

    res = _call_tool(mcp, "article_get_job", {"job_id": "j-slow", "wait": True})
    assert res["ok"] is True
    assert res["timed_out"] is True
    assert res["hint"] == TIMEOUT_HINT


def test_article_wait_guards_missing_job_id_on_non_json_200():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, text="<html>ok</html>", headers={"content-type": "text/html"})
        return httpx.Response(404)

    mcp = _build_mcp(handler)

    for tool_name, args in (
        ("article_run_url", {"pipeline_id": "p1", "source_url": "https://example.com", "wait": True}),
        ("article_run_text", {"pipeline_id": "p1", "title": "T", "content": "C", "wait": True}),
        ("article_manage_job", {"job_id": "j1", "action": "retry", "wait": True}),
    ):
        res = _call_tool(mcp, tool_name, args)
        assert res["ok"] is False
        assert res["error_code"] == "upstream_error"
        assert "job_id" in res["message"]
