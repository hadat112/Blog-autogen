from __future__ import annotations

from typing import Any

import httpx

from mcp_server.config import McpConfig


_STATUS_TO_CODE = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "validation_error",
    502: "upstream_error",
}


class McpApiError(Exception):
    def __init__(self, error_code: str, message: str, status_code: int | None = None):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.error_code,
            "message": self.message,
        }


class StoryAutogenClient:
    def __init__(
        self,
        config: McpConfig,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.config = config
        self._transport = transport

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.config.api_url,
            timeout=self.config.http_timeout,
            transport=self._transport,
        )

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", path, params=params)

    async def post_json(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        return await self._request("POST", path, json=payload)

    async def post_form(self, path: str, data: dict[str, str]) -> Any:
        return await self._request("POST", path, data=data)

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            async with self._build_client() as client:
                response = await client.request(method, path, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise McpApiError(
                "backend_offline",
                f"Story Autogen backend is not running at {self.config.api_url}. "
                "Start it with ./dev.sh (or launch the Story Autogen app) and retry.",
            ) from exc
        except httpx.TimeoutException as exc:
            raise McpApiError(
                "upstream_error",
                f"Request to {path} timed out after {self.config.http_timeout}s.",
            ) from exc
        except httpx.HTTPError as exc:
            raise McpApiError("request_error", f"HTTP error calling {path}: {exc}") from exc

        if response.status_code >= 400:
            raise self._parse_error(path, response)

        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type:
            return response.json()
        return {"status": "ok", "status_code": response.status_code}

    def _parse_error(self, path: str, response: httpx.Response) -> McpApiError:
        body: dict[str, Any] = {}
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                body = parsed
        except ValueError:
            pass

        message = str(body.get("message") or body.get("detail") or response.reason_phrase or "Request failed")
        if response.status_code == 503 and path.startswith("/api/story-studio"):
            return McpApiError("studio_worker_offline", message, status_code=503)

        error_code = str(body.get("code") or _STATUS_TO_CODE.get(response.status_code, "request_error"))
        return McpApiError(error_code, message, status_code=response.status_code)
