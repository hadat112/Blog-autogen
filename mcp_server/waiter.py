from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")

MAX_WAIT_SECONDS = 600.0
TIMEOUT_HINT = (
    "Task is still running on the server; call the corresponding *_get_* tool "
    "with wait=true to continue waiting."
)


async def wait_until(
    fetch: Callable[[], Awaitable[T]],
    is_done: Callable[[T], bool],
    *,
    timeout_seconds: float,
    poll_interval: float,
) -> tuple[T, bool]:
    capped_timeout = max(0.0, min(float(timeout_seconds), MAX_WAIT_SECONDS))
    interval = max(0.01, float(poll_interval))
    deadline = time.monotonic() + capped_timeout

    latest = await fetch()
    while not is_done(latest):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return latest, True
        await asyncio.sleep(min(interval, remaining))
        latest = await fetch()

    return latest, False
