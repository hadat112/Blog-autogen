from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from mcp.server.mcpserver import MCPServer

from mcp_server.client import McpApiError, StoryAutogenClient
from mcp_server.projections import (
    extract_studio_section,
    project_studio_distribution,
    project_studio_run,
    project_studio_run_list_item,
)
from mcp_server.waiter import TIMEOUT_HINT, wait_until

_ACTIVE_RUN_STATUSES = {"queued", "running", "revising", "cancelling"}
_ACTIVE_DIST_STATUSES = {"queued", "running", "translating", "waiting_translation", "publishing", "cancelling"}


def _req_id(request_id: str) -> str:
    cleaned = request_id.strip()
    return cleaned if cleaned else f"mcp-{uuid4()}"


def _is_distribution_done(raw: dict[str, Any]) -> bool:
    for tr in raw.get("translations") or []:
        if str(tr.get("status") or "") in _ACTIVE_DIST_STATUSES:
            return False
    for dl in raw.get("deliveries") or []:
        status = str(dl.get("status") or "")
        if status in _ACTIVE_DIST_STATUSES or (status == "ready" and bool(dl.get("auto_publish"))):
            return False
    return True


async def _wait_for_run(
    client: StoryAutogenClient,
    run_id: str,
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    resolved_timeout = client.config.wait_timeout if timeout_seconds is None else timeout_seconds
    raw, timed_out = await wait_until(
        lambda: client.get(f"/api/story-studio/runs/{run_id}"),
        lambda r: str(r.get("status") or "") not in _ACTIVE_RUN_STATUSES,
        timeout_seconds=resolved_timeout,
        poll_interval=client.config.poll_interval,
    )
    out = {"ok": True, **project_studio_run(raw), "timed_out": timed_out}
    if timed_out:
        out["hint"] = TIMEOUT_HINT
    return out


async def _wait_for_distribution(
    client: StoryAutogenClient,
    run_id: str,
    draft_version: int,
    *,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    resolved_timeout = client.config.wait_timeout if timeout_seconds is None else timeout_seconds
    raw, timed_out = await wait_until(
        lambda: client.get(
            f"/api/story-studio/runs/{run_id}/distribution",
            params={"draft_version": draft_version},
        ),
        _is_distribution_done,
        timeout_seconds=resolved_timeout,
        poll_interval=client.config.poll_interval,
    )
    out = {"ok": True, **project_studio_distribution(raw), "timed_out": timed_out}
    if timed_out:
        out["hint"] = TIMEOUT_HINT
    return out


def register_studio_tools(mcp: MCPServer, client: StoryAutogenClient) -> None:
    @mcp.tool()
    async def studio_list_runs(page: int = 1) -> dict[str, Any]:
        """List recent Story Studio runs (compact summary)."""
        try:
            rows = await client.get("/api/story-studio/runs", params={"page": max(1, int(page))})
            runs = [project_studio_run_list_item(r) for r in (rows or [])]
            return {"ok": True, "page": max(1, int(page)), "count": len(runs), "runs": runs}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_start_run(
        brief: str,
        target_words: int = 3000,
        wait: bool = False,
        timeout_seconds: int | None = None,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Start a new English master Story Studio run. Set wait=true to poll server-side."""
        try:
            created = await client.post_json(
                "/api/story-studio/runs",
                {
                    "brief": brief,
                    "target_words": target_words,
                    "request_id": _req_id(request_id),
                },
            )
            if not wait:
                return {"ok": True, **project_studio_run_list_item(created)}
            run_id = created.get("id") if isinstance(created, dict) else None
            if not run_id:
                return {
                    "ok": False,
                    "error_code": "upstream_error",
                    "message": "Backend did not return a run id for studio_start_run.",
                }
            return await _wait_for_run(client, str(run_id), timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_get_run(
        run_id: str,
        wait: bool = False,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Get compact Story Studio run status, hook, and word counts (omits full body)."""
        try:
            if wait:
                return await _wait_for_run(client, run_id, timeout_seconds=timeout_seconds)
            raw = await client.get(f"/api/story-studio/runs/{run_id}")
            return {"ok": True, **project_studio_run(raw)}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_read_content(
        run_id: str,
        section: Literal["hook", "part1", "part2", "full"] = "hook",
        version: int | None = None,
    ) -> dict[str, Any]:
        """Read only the requested story section (hook, part1, part2, or full) from a Studio run."""
        try:
            raw = await client.get(f"/api/story-studio/runs/{run_id}")
            return extract_studio_section(raw, section=section, version=version)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_update_run(
        run_id: str,
        draft_version: int,
        action: Literal["save_hook", "revise", "approve", "finalize"],
        text: str = "",
        wait: bool = False,
        timeout_seconds: int | None = None,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Edit hook, request revision, approve, or finalize a Story Studio run."""
        rid = _req_id(request_id)
        try:
            if action == "save_hook":
                res = await client.post_json(
                    f"/api/story-studio/runs/{run_id}/hook",
                    {"draft_version": draft_version, "hook": text, "request_id": rid},
                )
            elif action in ("revise", "approve"):
                res = await client.post_json(
                    f"/api/story-studio/runs/{run_id}/reviews",
                    {"draft_version": draft_version, "decision": action, "note": text, "request_id": rid},
                )
                if action == "revise" and wait:
                    return await _wait_for_run(client, run_id, timeout_seconds=timeout_seconds)
            else:
                res = await client.post_json(
                    f"/api/story-studio/runs/{run_id}/finalize",
                    {"draft_version": draft_version, "request_id": rid},
                )
            return {"ok": True, "run_id": res.get("id", run_id), "status": res.get("status"), "draft_version": res.get("draft_version")}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_distribute(
        run_id: str,
        draft_version: int,
        pipeline_ids: list[str],
        translation_account_id: str,
        action: Literal["translate", "translate_publish"] = "translate_publish",
        wait: bool = False,
        timeout_seconds: int | None = None,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Submit a finalized Story Studio version for translation and optional publishing."""
        try:
            raw = await client.post_json(
                f"/api/story-studio/runs/{run_id}/distribution",
                {
                    "draft_version": draft_version,
                    "pipeline_ids": pipeline_ids,
                    "translation_account_id": translation_account_id,
                    "action": action,
                    "request_id": _req_id(request_id),
                },
            )
            if not wait:
                return {"ok": True, **project_studio_distribution(raw)}
            return await _wait_for_distribution(client, run_id, draft_version, timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_get_distribution(
        run_id: str,
        draft_version: int,
        wait: bool = False,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Get compact translation and per-site delivery statuses (flags publish_unknown)."""
        try:
            if wait:
                return await _wait_for_distribution(client, run_id, draft_version, timeout_seconds=timeout_seconds)
            raw = await client.get(
                f"/api/story-studio/runs/{run_id}/distribution",
                params={"draft_version": draft_version},
            )
            return {"ok": True, **project_studio_distribution(raw)}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def studio_manage(
        target_type: Literal["run", "distribution", "translation", "delivery"],
        target_id: str,
        action: Literal["cancel", "retry", "publish", "update"],
        draft_version: int | None = None,
        request_id: str = "",
    ) -> dict[str, Any]:
        """Cancel/retry/publish/update Studio runs, distributions, translations, or deliveries."""
        rid = _req_id(request_id)
        routes: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {
            ("run", "retry"): (f"/api/story-studio/runs/{target_id}/retry", {"request_id": rid}),
            ("translation", "cancel"): (f"/api/story-studio/translations/{target_id}/cancel", {"request_id": rid}),
            ("translation", "retry"): (f"/api/story-studio/translations/{target_id}/retry", {"request_id": rid}),
            ("delivery", "cancel"): (f"/api/story-studio/deliveries/{target_id}/cancel", {"request_id": rid}),
            ("delivery", "publish"): (f"/api/story-studio/deliveries/{target_id}/publish", {"request_id": rid}),
            ("delivery", "update"): (f"/api/story-studio/deliveries/{target_id}/update", {"request_id": rid}),
        }
        if target_type == "distribution" and action == "cancel":
            if not draft_version or draft_version <= 0:
                return {
                    "ok": False,
                    "error_code": "bad_request",
                    "message": "draft_version (> 0) is required to cancel a distribution.",
                }
            path = f"/api/story-studio/runs/{target_id}/distribution/cancel"
            payload: dict[str, Any] = {"draft_version": draft_version, "request_id": rid}
        elif (target_type, action) in routes:
            path, payload = routes[(target_type, action)]
        else:
            return {
                "ok": False,
                "error_code": "invalid_action",
                "message": f"Action '{action}' is not supported for target_type '{target_type}'.",
            }

        try:
            res = await client.post_json(path, payload)
            if target_type == "run" and isinstance(res, dict):
                res = project_studio_run_list_item(res)
            return {"ok": True, "target_type": target_type, "target_id": target_id, "action": action, "result": res}
        except McpApiError as exc:
            return exc.to_dict()
