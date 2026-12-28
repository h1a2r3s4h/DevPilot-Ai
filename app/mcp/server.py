import asyncio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from app.services.mcp_service import (
    MCP_TOOLS_METADATA,
    ensure_local_crewai_storage,
    execute_mcp_tool,
)

# Configure local storage before any downstream agent/CrewAI imports occur
ensure_local_crewai_storage()

app = Server("devpilot-ai")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name=tool["name"],
            description=tool["description"],
            inputSchema=tool["inputSchema"],
        )
        for tool in MCP_TOOLS_METADATA
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    outcome = execute_mcp_tool(name, arguments or {})
    return [TextContent(type="text", text=outcome.get("result") or outcome.get("error", "Unknown error"))]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
