import os
import sys
import types
from typing import Any, Dict, List

from app.core.guardrails import guardrails


def ensure_local_crewai_storage() -> None:
    """Configure workspace-local storage so standalone MCP runs never fail on OS app-data dirs."""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    data_storage = os.path.join(project_root, "data", "app_storage")
    os.makedirs(data_storage, exist_ok=True)
    os.environ.setdefault("CREWAI_STORAGE_DIR", data_storage)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    try:
        import appdirs
        appdirs.user_data_dir = lambda *a, **kw: data_storage
    except Exception:
        pass

    try:
        if "crewai.cli.authentication.token" not in sys.modules:
            class _AuthError(Exception):
                pass
            token_mod = types.ModuleType("crewai.cli.authentication.token")
            token_mod.AuthError = _AuthError
            token_mod.get_auth_token = lambda: None
            sys.modules["crewai.cli.authentication.token"] = token_mod
    except Exception:
        pass


MCP_TOOLS_METADATA: List[Dict[str, Any]] = [
    {
        "name": "search_codebase",
        "description": "Search the indexed codebase using hybrid BM25 + FAISS + Cross-Encoder reranking",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ask_devpilot",
        "description": "Ask DevPilot AI a codebase-grounded question",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Question to ask"},
            },
            "required": ["question"],
        },
    },
    {
        "name": "run_agent",
        "description": "Run multi-agent LangGraph pipeline to plan, write, test, and verify code",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Task for agents to execute"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "web_search",
        "description": "Search the live web for external Python, framework, or library documentation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
            },
            "required": ["query"],
        },
    },
]


def execute_mcp_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a registered MCP tool with prompt-injection guardrails and secret redaction."""
    args = arguments or {}
    raw_input = str(
        args.get("query")
        or args.get("question")
        or args.get("task")
        or ""
    ).strip()

    if name not in {t["name"] for t in MCP_TOOLS_METADATA}:
        return {"error": f"Unknown tool: {name}", "result": f"Unknown tool: {name}"}

    if not raw_input:
        return {"error": "Missing required input argument.", "result": "Missing required input argument."}

    guard_check = guardrails.inspect_prompt(raw_input)
    if not guard_check.is_safe:
        blocked_msg = f"🛡️ Security Guardrail Block: {guard_check.reason}"
        return {"error": blocked_msg, "result": blocked_msg}

    if name == "search_codebase":
        from app.services.rag_service import query_rag
        text = query_rag(raw_input)
        return {"result": guardrails.redact_secrets(text or "No results found.")}

    if name == "ask_devpilot":
        from app.services.rag_service import query_rag
        from app.services.llm_provider import get_llm_response

        context = query_rag(raw_input) or "No indexed repository context found."
        prompt = (
            "Answer the question using ONLY facts grounded in the Repository Context below.\n\n"
            f"Repository Context:\n{context}\n\n"
            f"Question: {raw_input}\n\nAnswer:"
        )
        response = get_llm_response(prompt)
        return {"result": guardrails.redact_secrets(response or "Failed to generate LLM response.")}

    if name == "run_agent":
        ensure_local_crewai_storage()
        from app.agents.orchestrator import run_multi_agent_system

        result = run_multi_agent_system(raw_input)
        return {"result": guardrails.redact_secrets(result.get("final_output", "No output from agents."))}

    # web_search
    from app.tools.web_search_tool import WebSearchTool

    output = WebSearchTool().run(raw_input)
    return {"result": guardrails.redact_secrets(str(output))}
