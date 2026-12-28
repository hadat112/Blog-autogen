from __future__ import annotations

import os
from dataclasses import dataclass


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
        return value if value > 0 else default
    except ValueError:
        return default


@dataclass(frozen=True)
class McpConfig:
    api_url: str = "http://127.0.0.1:8000"
    http_timeout: float = 30.0
    wait_timeout: float = 180.0
    poll_interval: float = 3.0

    @classmethod
    def from_env(cls) -> "McpConfig":
        raw_url = os.getenv("STORY_AUTOGEN_API_URL", "http://127.0.0.1:8000").strip()
        api_url = (raw_url or "http://127.0.0.1:8000").rstrip("/")
        return cls(
            api_url=api_url,
            http_timeout=_env_float("STORY_AUTOGEN_HTTP_TIMEOUT", 30.0),
            wait_timeout=_env_float("STORY_AUTOGEN_WAIT_TIMEOUT", 180.0),
            poll_interval=_env_float("STORY_AUTOGEN_POLL_INTERVAL", 3.0),
        )
