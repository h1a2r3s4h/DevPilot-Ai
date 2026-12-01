import json
from typing import Any, Dict, List, Optional
from app.core.guardrails import guardrails
from app.tools.rag_search_tool import RAGSearchTool
from app.tools.memory_tool import MemoryTool
from app.tools.code_execution_tool import CodeExecutionTool
from app.tools.web_search_tool import WebSearchTool


class ToolRegistry:
    def __init__(self):
        self._tools = {}
        self._register_defaults()

    def _register_defaults(self):
        for tool in [RAGSearchTool(), MemoryTool(), CodeExecutionTool(), WebSearchTool()]:
            self._tools[tool.name] = tool

    def get(self, name: str):
        return self._tools.get(name)

    def all(self):
        return self._tools

    def describe(self) -> str:
        return "\n".join([
            f"- {name}: {tool.description}"
            for name, tool in self._tools.items()
        ])

    def to_openai_tools(self, names: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Return OpenAI function-calling tool definitions for selected (or all) registered tools."""
        selected = self._tools.values() if names is None else [
            self._tools[n] for n in names if n in self._tools
        ]
        return [tool.to_openai_schema() for tool in selected]

    def execute_tool_call(self, name: str, raw_arguments: Any) -> str:
        """Safely parse tool arguments, run the tool, and redact sensitive credentials."""
        tool = self.get(name)
        if not tool:
            return f"Error: Tool '{name}' is not registered."

        arg_value = ""
        if isinstance(raw_arguments, dict):
            arg_value = str(
                raw_arguments.get(tool.arg_name)
                or next(iter(raw_arguments.values()), "")
            )
        elif isinstance(raw_arguments, str):
            raw_str = raw_arguments.strip()
            if raw_str.startswith("{"):
                try:
                    parsed = json.loads(raw_str)
                    if isinstance(parsed, dict):
                        arg_value = str(
                            parsed.get(tool.arg_name)
                            or next(iter(parsed.values()), "")
                        )
                    else:
                        arg_value = str(parsed)
                except json.JSONDecodeError:
                    arg_value = raw_str
            else:
                arg_value = raw_str

        try:
            result = tool.run(arg_value)
            return guardrails.redact_secrets(str(result))
        except Exception as exc:
            return f"Tool '{name}' execution failed: {exc}"


tool_registry = ToolRegistry()