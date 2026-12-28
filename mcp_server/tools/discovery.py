from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from mcp.server.mcpserver import MCPServer

from mcp_server.client import McpApiError, StoryAutogenClient
from mcp_server.projections import project_account, project_pipeline


def _is_worker_ready(heartbeat: Any) -> bool:
    if not heartbeat or not isinstance(heartbeat, str):
        return False
    try:
        parsed = datetime.fromisoformat(heartbeat)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        delta = (now - parsed).total_seconds()
        return delta < 30
    except ValueError:
        return False


def register_discovery_tools(mcp: MCPServer, client: StoryAutogenClient) -> None:
    @mcp.tool()
    async def health_check() -> dict[str, Any]:
        """Check if local Story Autogen API and Story Studio worker are online."""
        try:
            await client.get("/")
        except McpApiError as exc:
            return {**exc.to_dict(), "api_online": False, "api_url": client.config.api_url}

        studio_worker_ready = False
        active_index_version = None
        library_sources = 0
        try:
            studio = await client.get("/api/story-studio/status")
            if isinstance(studio, dict):
                worker = studio.get("worker") if isinstance(studio.get("worker"), dict) else {}
                studio_worker_ready = _is_worker_ready(worker.get("heartbeat"))
                active_index_version = studio.get("active_index_version")
                library_sources = int(studio.get("library_sources") or 0)
        except McpApiError:
            pass

        return {
            "ok": True,
            "api_online": True,
            "api_url": client.config.api_url,
            "studio_worker_ready": studio_worker_ready,
            "active_index_version": active_index_version,
            "library_sources": library_sources,
        }

    @mcp.tool()
    async def list_pipelines(
        query: str = "",
        language: str = "",
        active_only: bool = True,
    ) -> dict[str, Any]:
        """List configured publishing pipelines (compact summary without prompts)."""
        try:
            rows = await client.get("/pipelines")
        except McpApiError as exc:
            return exc.to_dict()

        q = query.strip().casefold()
        lang = language.strip().casefold()
        projected = []
        for raw in rows or []:
            item = project_pipeline(raw)
            if active_only and not item["is_active"]:
                continue
            if lang and lang not in str(item.get("language") or "").casefold():
                continue
            if q:
                haystack = f"{item.get('id', '')} {item.get('name', '')} {item.get('language', '')}".casefold()
                if q not in haystack:
                    continue
            projected.append(item)

        return {"ok": True, "count": len(projected), "pipelines": projected}

    @mcp.tool()
    async def list_accounts(account_type: str = "") -> dict[str, Any]:
        """List configured accounts with secrets redacted. Filter by ai, wp, fb, or tg."""
        try:
            rows = await client.get("/accounts")
        except McpApiError as exc:
            return exc.to_dict()

        wanted = account_type.strip().casefold()
        projected = []
        for raw in rows or []:
            item = project_account(raw)
            if wanted and str(item.get("type") or "").casefold() != wanted:
                continue
            projected.append(item)

        return {"ok": True, "count": len(projected), "accounts": projected}

    @mcp.tool()
    async def list_languages(active_only: bool = True) -> dict[str, Any]:
        """List configured languages."""
        try:
            rows = await client.get("/languages")
        except McpApiError as exc:
            return exc.to_dict()

        items = [
            {
                "code": r.get("code"),
                "display_name": r.get("display_name"),
                "is_active": bool(r.get("is_active", True)),
            }
            for r in (rows or [])
            if not active_only or bool(r.get("is_active", True))
        ]
        return {"ok": True, "count": len(items), "languages": items}
