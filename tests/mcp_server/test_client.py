import asyncio
import httpx
import pytest

from mcp_server.config import McpConfig
from mcp_server.client import McpApiError, StoryAutogenClient


def test_config_from_env_defaults(monkeypatch):
    for key in (
        "STORY_AUTOGEN_API_URL",
        "STORY_AUTOGEN_HTTP_TIMEOUT",
        "STORY_AUTOGEN_WAIT_TIMEOUT",
        "STORY_AUTOGEN_POLL_INTERVAL",
    ):
        monkeypatch.delenv(key, raising=False)

    cfg = McpConfig.from_env()
    assert cfg.api_url == "http://127.0.0.1:8000"
    assert cfg.http_timeout == 30.0
    assert cfg.wait_timeout == 180.0
    assert cfg.poll_interval == 3.0


def test_config_from_env_overrides(monkeypatch):
    monkeypatch.setenv("STORY_AUTOGEN_API_URL", "http://127.0.0.1:9000/")
    monkeypatch.setenv("STORY_AUTOGEN_HTTP_TIMEOUT", "15")
    monkeypatch.setenv("STORY_AUTOGEN_WAIT_TIMEOUT", "120")
    monkeypatch.setenv("STORY_AUTOGEN_POLL_INTERVAL", "1.5")

    cfg = McpConfig.from_env()
    assert cfg.api_url == "http://127.0.0.1:9000"
    assert cfg.http_timeout == 15.0
    assert cfg.wait_timeout == 120.0
    assert cfg.poll_interval == 1.5


def test_client_get_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/pipelines"
        return httpx.Response(200, json=[{"id": "p1"}])

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    result = asyncio.run(client.get("/pipelines"))
    assert result == [{"id": "p1"}]


def test_client_backend_offline():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    with pytest.raises(McpApiError) as exc_info:
        asyncio.run(client.get("/"))
    assert exc_info.value.error_code == "backend_offline"
    assert "dev.sh" in exc_info.value.message


def test_client_studio_worker_offline_503():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"code": "request_error", "message": "Studio worker is offline."},
        )

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    with pytest.raises(McpApiError) as exc_info:
        asyncio.run(client.post_json("/api/story-studio/runs", {"brief": "test"}))
    assert exc_info.value.error_code == "studio_worker_offline"


def test_client_conflict_409_preserves_code_and_message():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"code": "conflict", "message": "Build a narrative index first"},
        )

    client = StoryAutogenClient(McpConfig.from_env(), transport=httpx.MockTransport(handler))
    with pytest.raises(McpApiError) as exc_info:
        asyncio.run(client.post_json("/api/story-studio/runs", {"brief": "test"}))
    assert exc_info.value.to_dict() == {
        "ok": False,
        "error_code": "conflict",
        "message": "Build a narrative index first",
    }
