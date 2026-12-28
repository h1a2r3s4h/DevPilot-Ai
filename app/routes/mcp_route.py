from fastapi import APIRouter
from pydantic import BaseModel

from app.services.mcp_service import MCP_TOOLS_METADATA, execute_mcp_tool

router = APIRouter()


class MCPToolRequest(BaseModel):
    tool: str
    arguments: dict


@router.get("/mcp/tools")
def get_tools():
    return {
        "tools": [
            {
                "name": tool["name"],
                "description": tool["description"],
                "inputSchema": tool["inputSchema"],
            }
            for tool in MCP_TOOLS_METADATA
        ]
    }


@router.post("/mcp/call")
def call_tool(request: MCPToolRequest):
    outcome = execute_mcp_tool(request.tool, request.arguments)
    if "error" in outcome and outcome["error"].startswith("Unknown tool"):
        return {"error": "Unknown tool"}
    if "error" in outcome:
        return {"error": outcome["error"], "result": outcome["result"]}
    return {"result": outcome["result"]}
