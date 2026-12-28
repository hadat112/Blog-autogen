import asyncio
import json
import subprocess
import sys

from mcp_server.server import create_server


EXPECTED_TOOLS = {
    "health_check",
    "list_pipelines",
    "list_accounts",
    "list_languages",
    "article_run_url",
    "article_run_text",
    "article_get_job",
    "article_list_jobs",
    "article_manage_job",
    "studio_list_runs",
    "studio_start_run",
    "studio_get_run",
    "studio_read_content",
    "studio_update_run",
    "studio_distribute",
    "studio_get_distribution",
    "studio_manage",
}


def test_server_registers_exact_17_tools():
    mcp = create_server()
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == EXPECTED_TOOLS


def test_stdio_entrypoint_speaks_clean_jsonrpc():
    init_req = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "smoke-test", "version": "1.0"},
        },
    })
    initialized_notif = json.dumps({
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
    })
    list_req = json.dumps({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
        "params": {},
    })

    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        proc.stdin.write(f"{init_req}\n")
        proc.stdin.flush()
        init_line = proc.stdout.readline()
        assert init_line, f"Missing initialize reply; stderr={proc.stderr.read()}"

        proc.stdin.write(f"{initialized_notif}\n{list_req}\n")
        proc.stdin.flush()
        tools_line = proc.stdout.readline()
        assert tools_line, f"Missing tools/list reply; stderr={proc.stderr.read()}"

        proc.stdin.close()
        remaining_stdout = proc.stdout.read()
        stderr = proc.stderr.read()
        rc = proc.wait(timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    assert rc == 0, stderr
    all_stdout = init_line + tools_line + remaining_stdout
    lines = [line for line in all_stdout.splitlines() if line.strip()]
    assert len(lines) >= 2
    parsed = [json.loads(line) for line in lines]
    assert all(msg.get("jsonrpc") == "2.0" for msg in parsed)
    init_reply = next(msg for msg in parsed if msg.get("id") == 1)
    assert init_reply["result"]["serverInfo"]["name"] == "story-autogen"
    tools_reply = next(msg for msg in parsed if msg.get("id") == 2)
    tool_names = {t["name"] for t in tools_reply["result"]["tools"]}
    assert tool_names == EXPECTED_TOOLS
