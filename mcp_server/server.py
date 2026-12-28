from __future__ import annotations

import httpx
from mcp.server.mcpserver import MCPServer

from mcp_server.client import StoryAutogenClient
from mcp_server.config import McpConfig
from mcp_server.tools.articles import register_article_tools
from mcp_server.tools.discovery import register_discovery_tools
from mcp_server.tools.studio import register_studio_tools


def create_server(
    config: McpConfig | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> MCPServer:
    """Create and configure the Story Autogen MCP server with all 17 tools."""
    cfg = config or McpConfig.from_env()
    client = StoryAutogenClient(cfg, transport=transport)
    mcp = MCPServer("story-autogen")
    register_discovery_tools(mcp, client)
    register_article_tools(mcp, client)
    register_studio_tools(mcp, client)
    return mcp
