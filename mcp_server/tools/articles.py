from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from mcp_server.client import McpApiError, StoryAutogenClient
from mcp_server.projections import project_job
from mcp_server.waiter import TIMEOUT_HINT, wait_until

_TERMINAL_JOB_STATUSES = {"success", "failed", "cancelled"}


async def _wait_for_job(
    client: StoryAutogenClient,
    job_id: str,
    *,
    timeout_seconds: float | None = None,
    include_logs: bool = False,
) -> dict[str, Any]:
    resolved_timeout = client.config.wait_timeout if timeout_seconds is None else timeout_seconds
    raw, timed_out = await wait_until(
        lambda: client.get(f"/jobs/{job_id}"),
        lambda job: str(job.get("status") or "") in _TERMINAL_JOB_STATUSES,
        timeout_seconds=resolved_timeout,
        poll_interval=client.config.poll_interval,
    )
    out = {"ok": True, **project_job(raw, include_logs=include_logs), "timed_out": timed_out}
    if timed_out:
        out["hint"] = TIMEOUT_HINT
    return out


def register_article_tools(mcp: MCPServer, client: StoryAutogenClient) -> None:
    @mcp.tool()
    async def article_run_url(
        pipeline_id: str,
        source_url: str,
        mode: Literal["v1", "v2"] = "v1",
        use_proxy: bool = False,
        use_enrichment: bool = False,
        wait: bool = False,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Run V1/V2 article workflow from a source URL. Set wait=true to poll server-side."""
        try:
            created = await client.post_json(
                "/article-workflows/run",
                {
                    "pipeline_id": pipeline_id,
                    "source_url": source_url,
                    "mode": mode,
                    "use_proxy": use_proxy,
                    "use_enrichment": use_enrichment,
                },
            )
            if not wait:
                return {"ok": True, **created}
            job_id = created.get("job_id") if isinstance(created, dict) else None
            if not job_id:
                return {
                    "ok": False,
                    "error_code": "upstream_error",
                    "message": "Backend did not return a job_id for article_run_url.",
                }
            return await _wait_for_job(client, str(job_id), timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_run_text(
        pipeline_id: str,
        title: str,
        content: str,
        mode: Literal["v1", "v2"] = "v1",
        image_url: str = "",
        wait: bool = False,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Run V1/V2 article workflow from direct title and plain text content."""
        try:
            created = await client.post_form(
                "/article-workflows/run-text",
                {
                    "pipeline_id": pipeline_id,
                    "mode": mode,
                    "title": title,
                    "content": content,
                    "image_url": image_url,
                },
            )
            if not wait:
                return {"ok": True, **created}
            job_id = created.get("job_id") if isinstance(created, dict) else None
            if not job_id:
                return {
                    "ok": False,
                    "error_code": "upstream_error",
                    "message": "Backend did not return a job_id for article_run_text.",
                }
            return await _wait_for_job(client, str(job_id), timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_get_job(
        job_id: str,
        wait: bool = False,
        timeout_seconds: int | None = None,
        include_logs: bool = False,
    ) -> dict[str, Any]:
        """Get compact status and published URLs for an article job."""
        try:
            if wait:
                return await _wait_for_job(
                    client, job_id, timeout_seconds=timeout_seconds, include_logs=include_logs
                )
            raw = await client.get(f"/jobs/{job_id}")
            return {"ok": True, **project_job(raw, include_logs=include_logs)}
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_list_jobs(
        status_group: Literal["active", "history"] = "active",
        page: int = 1,
        page_size: int = 10,
    ) -> dict[str, Any]:
        """List active or historical article jobs (compact summary)."""
        try:
            capped_size = max(1, min(int(page_size), 25))
            data = await client.get(
                "/jobs",
                params={"status_group": status_group, "page": max(1, int(page)), "page_size": capped_size},
            )
            items = [
                project_job(item, include_logs=False, include_failed_logs=False)
                for item in (data.get("items") or [])
            ]
            return {
                "ok": True,
                "total": data.get("total", len(items)),
                "page": data.get("page", page),
                "total_pages": data.get("total_pages", 1),
                "jobs": items,
            }
        except McpApiError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def article_manage_job(
        job_id: str,
        action: Literal["cancel", "retry"],
        wait: bool = False,
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Cancel a running job or retry a failed/cancelled article job."""
        try:
            if action == "cancel":
                res = await client.post_json(f"/jobs/{job_id}/cancel")
                return {"ok": True, "job_id": job_id, "result": res}
            created = await client.post_json(f"/article-workflows/{job_id}/retry")
            if not wait:
                return {"ok": True, **created}
            retry_job_id = created.get("job_id") if isinstance(created, dict) else None
            if not retry_job_id:
                return {
                    "ok": False,
                    "error_code": "upstream_error",
                    "message": "Backend did not return a job_id for article_manage_job retry.",
                }
            return await _wait_for_job(client, str(retry_job_id), timeout_seconds=timeout_seconds)
        except McpApiError as exc:
            return exc.to_dict()
