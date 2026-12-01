"""Automated Agent Trajectory, Native Function Calling, and Safety Evaluation Suite.

Run offline checks:
    PYTHONPATH=. ./venv/bin/python tests/eval_agent.py

Run with live OpenRouter planner/orchestrator + LLM-as-a-judge scoring:
    PYTHONPATH=. ./venv/bin/python tests/eval_agent.py --live
"""
import argparse
import json
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

# Ensure CrewAI uses workspace-local storage & never attempts macOS keychain/cloud token writes
_data_storage = Path(__file__).parent.parent / "data" / "app_storage"
_data_storage.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("CREWAI_STORAGE_DIR", str(_data_storage))

try:
    import appdirs
    appdirs.user_data_dir = lambda *a, **kw: str(_data_storage)
except Exception:
    pass

if "crewai.cli.authentication.token" not in sys.modules:
    class _AuthError(Exception):
        pass
    _token_mod = types.ModuleType("crewai.cli.authentication.token")
    _token_mod.AuthError = _AuthError
    _token_mod.get_auth_token = lambda: None
    sys.modules["crewai.cli.authentication.token"] = _token_mod

from app.tools.tool_registry import tool_registry
from app.services.llm_provider import run_llm_with_tools, get_llm_response
from app.agents.planner_agent import PlanStep, ExecutionPlan


class _MockToolCall:
    def __init__(self, call_id: str, name: str, arguments: str):
        self.id = call_id
        self.function = SimpleNamespace(name=name, arguments=arguments)


class _MockClient:
    """Deterministic OpenAI-compatible client simulating 1 tool call then final answer."""

    def __init__(self):
        self.calls = 0
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.calls += 1
        assert "tools" in kwargs and len(kwargs["tools"]) >= 1
        if self.calls == 1:
            tc = _MockToolCall(
                call_id="call_mock_1",
                name="code_executor",
                arguments=json.dumps({"code": "print(2 + 2)"}),
            )
            msg = SimpleNamespace(content="", tool_calls=[tc])
        else:
            # Verify tool execution result was fed back into messages
            tool_msgs = [m for m in kwargs["messages"] if m.get("role") == "tool"]
            assert len(tool_msgs) == 1
            msg = SimpleNamespace(
                content=f"Verified output from sandbox tool: {tool_msgs[0]['content']}",
                tool_calls=[],
            )
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def run_langgraph_orchestrator_eval() -> dict:
    """Verify compiled LangGraph StateGraph routing and conditional self-healing edges."""
    import app.agents.orchestrator as orch
    from app.agents.agent_output import AgentOutput

    orig_plan_task = orch.plan_task
    orig_agent_map = dict(orch.AGENT_MAP)
    exec_attempts = 0

    def mock_plan_task(_query: str) -> dict:
        return {
            "steps": [
                {"agent": "coder", "tools": ["rag_search"], "instruction": "Write initial snippet"},
                {"agent": "executor", "tools": ["code_executor"], "instruction": "Execute snippet"},
            ]
        }

    def mock_coder(instruction: str, tools: list) -> AgentOutput:
        return AgentOutput(
            agent="coder", status="success", output="```python\nprint(1/0)\n```", tools_used=tools
        )

    def mock_debugger(instruction: str, tools: list, previous_output: str = "") -> AgentOutput:
        return AgentOutput(
            agent="debugger", status="success", output="```python\nprint('ok')\n```", tools_used=tools
        )

    def mock_executor(instruction: str, tools: list, previous_output: str = "") -> AgentOutput:
        nonlocal exec_attempts
        exec_attempts += 1
        if exec_attempts == 1:
            return AgentOutput(
                agent="executor", status="error", output="❌ Error: ZeroDivisionError", tools_used=tools
            )
        return AgentOutput(
            agent="executor", status="success", output="✅ Output (Sandboxed): ok", tools_used=tools
        )

    try:
        orch.plan_task = mock_plan_task
        orch.AGENT_MAP.update({"coder": mock_coder, "debugger": mock_debugger, "executor": mock_executor})
        res = orch.run_multi_agent_system("Test LangGraph self-healing flow")
        streamed = list(orch.stream_multi_agent_system("Test LangGraph self-healing flow"))
        agent_names = [step["agent"] for step in res["results"]]
        assert agent_names == [
            "planner",
            "coder",
            "executor",
            "debugger (self-heal #1)",
            "executor (verify #1)",
        ], f"Unexpected trajectory: {agent_names}"
        assert len(streamed) >= 3
        assert "✅ Output" in res["final_output"]
        return {"langgraph_state_graph": "PASS", "trajectory": agent_names}
    finally:
        orch.plan_task = orig_plan_task
        orch.AGENT_MAP.clear()
        orch.AGENT_MAP.update(orig_agent_map)


def run_offline_agent_eval() -> dict:
    """Verify tool schemas, planner schema, LangGraph StateGraph, and native tool-calling loop."""
    schemas = tool_registry.to_openai_tools()
    schema_names = {s["function"]["name"] for s in schemas}
    expected_tools = {"rag_search", "memory_search", "code_executor", "web_search"}
    assert expected_tools.issubset(schema_names), f"Missing schemas: {expected_tools - schema_names}"

    # Verify structured planner accepts all registered tool types
    plan = ExecutionPlan(
        steps=[
            PlanStep(agent="coder", tools=["rag_search", "web_search"], instruction="Inspect code and docs"),
            PlanStep(agent="executor", tools=["code_executor"], instruction="Run verification"),
        ]
    )
    assert len(plan.steps) == 2

    # Run deterministic native function-calling ReAct loop
    mock_client = _MockClient()
    output, used = run_llm_with_tools(
        prompt="Compute 2 + 2 safely using a tool.",
        allowed_tools=["code_executor"],
        llm_client=mock_client,
    )
    assert mock_client.calls == 2
    assert used == ["code_executor"]
    assert output and "sandbox" in output.lower()

    # Run compiled LangGraph StateGraph self-healing trajectory verification
    graph_res = run_langgraph_orchestrator_eval()

    return {
        "schema_count": len(schemas),
        "native_tool_loop": "PASS",
        "tools_invoked": used,
        **graph_res,
    }


def run_live_agent_eval() -> list:
    """Run live multi-agent pipeline and score quality via LLM-as-a-judge."""
    from app.agents.orchestrator import run_multi_agent_system

    test_queries = [
        "Explain how Guardrails detects prompt injection in app/core/guardrails.py",
        "Write a small Python function to reverse words in a sentence and test it",
    ]
    results = []
    for query in test_queries:
        run_res = run_multi_agent_system(query)
        judge_prompt = f"""Score this multi-agent trajectory (1-5) for accuracy, tool appropriateness, and zero hallucinations.
Query: {query}
Steps executed: {run_res.get('steps_executed')}
Final Output:
{str(run_res.get('final_output', ''))[:2000]}

Return JSON only: {{"score": <1-5>, "reason": "<short reason>"}}"""
        judge_raw = get_llm_response(judge_prompt) or "{}"
        results.append({
            "query": query,
            "steps": run_res.get("steps_executed", 0),
            "judge": judge_raw.strip(),
        })
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DevPilot AI Agent Evaluation Suite")
    parser.add_argument("--live", action="store_true", help="Also run live LLM-as-a-judge agent trajectories")
    args = parser.parse_args()

    offline = run_offline_agent_eval()
    print(f"[Agent Eval - Offline] {json.dumps(offline)}")

    if args.live:
        live = run_live_agent_eval()
        print(f"[Agent Eval - Live] {json.dumps(live, indent=2)}")
