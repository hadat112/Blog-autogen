from __future__ import annotations

from mcp_server.server import create_server


def main() -> None:
    """Run the Story Autogen MCP server over stdio."""
    server = create_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
