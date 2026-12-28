import asyncio

from mcp_server.waiter import wait_until


def test_wait_until_returns_immediately_when_done():
    calls = 0

    async def fetch():
        nonlocal calls
        calls += 1
        return {"status": "success"}

    result, timed_out = asyncio.run(
        wait_until(fetch, lambda s: s["status"] == "success", timeout_seconds=5, poll_interval=0.01)
    )
    assert result == {"status": "success"}
    assert timed_out is False
    assert calls == 1


def test_wait_until_polls_until_terminal():
    states = [{"status": "queued"}, {"status": "running"}, {"status": "success"}]

    async def fetch():
        return states.pop(0)

    result, timed_out = asyncio.run(
        wait_until(fetch, lambda s: s["status"] == "success", timeout_seconds=5, poll_interval=0.01)
    )
    assert result == {"status": "success"}
    assert timed_out is False


def test_wait_until_times_out_without_cancelling():
    async def fetch():
        return {"status": "running", "progress": 40}

    result, timed_out = asyncio.run(
        wait_until(fetch, lambda s: s["status"] == "success", timeout_seconds=0.04, poll_interval=0.015)
    )
    assert result == {"status": "running", "progress": 40}
    assert timed_out is True
