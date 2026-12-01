from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.planner_agent import plan_task
from app.agents.coder_agent import run_coder
from app.agents.reviewer_agent import run_reviewer
from app.agents.debugger_agent import run_debugger
from app.agents.executor_agent import run_executor
from app.agents.agent_output import AgentOutput

# Registry mapping agent roles to their execution callable
AGENT_MAP = {
    "coder": run_coder,
    "reviewer": run_reviewer,
    "debugger": run_debugger,
    "executor": run_executor,
    "code_executor": run_executor,
}


class DevPilotGraphState(TypedDict):
    """Typed state flowing across nodes in the LangGraph multi-agent workflow."""

    user_query: str
    steps: List[Dict[str, Any]]
    current_step_idx: int
    previous_output: str
    results: List[Dict[str, Any]]
    heal_count: int
    max_self_heal_iterations: int


def _is_failure_output(last_result: Dict[str, Any] | None) -> bool:
    if not last_result:
        return False
    output_text = str(last_result.get("output", ""))
    return (
        last_result.get("status") == "error"
        or "❌ Error" in output_text
        or "Traceback (most recent call last)" in output_text
        or "SyntaxError" in output_text
        or "ModuleNotFoundError" in output_text
    )


def planner_node(state: DevPilotGraphState) -> Dict[str, Any]:
    """Generate structured ExecutionPlan via Instructor and initialize audit trail."""
    plan = plan_task(state["user_query"])
    steps = plan.get("steps", [])

    table_rows = "\n".join(
        [
            f"| **{i+1}** | `{s.get('agent', 'coder').upper()}` | {', '.join(f'`{t}`' for t in s.get('tools', [])) or '`direct`'} | {str(s.get('instruction', '')).replace('|', '/')} |"
            for i, s in enumerate(steps)
        ]
    )
    planner_summary = (
        f"## Orchestration Plan ({len(steps)} Stages)\n\n"
        f"| Stage | Agent | Tools | Objective |\n"
        f"| :--- | :--- | :--- | :--- |\n"
        f"{table_rows}"
    )
    planner_output = AgentOutput(
        agent="planner",
        status="success",
        output=planner_summary,
        tools_used=["planner_schema"],
        next_agent=steps[0].get("agent", "coder") if steps else None,
        confidence=1.0,
    ).model_dump()

    return {
        "steps": steps,
        "current_step_idx": 0,
        "results": state["results"] + [planner_output],
    }


def dispatch_step_node(state: DevPilotGraphState) -> Dict[str, Any]:
    """Execute the next planned agent node and append structured output."""
    idx = state["current_step_idx"]
    step = state["steps"][idx]
    agent_name = step.get("agent", "coder")
    tools = step.get("tools", [])
    instruction = step.get("instruction", state["user_query"])

    agent_fn = AGENT_MAP.get(agent_name)
    if not agent_fn:
        return {"current_step_idx": idx + 1}

    previous_output = state["previous_output"]
    try:
        if agent_name == "coder":
            result = agent_fn(instruction, tools)
        else:
            result = agent_fn(instruction, tools, previous_output)
        result_dict = result.model_dump()
        next_prev = result.output or previous_output
    except Exception as exc:
        result_dict = AgentOutput(
            agent=agent_name,
            status="error",
            output=str(exc),
            tools_used=tools,
            next_agent=None,
        ).model_dump()
        next_prev = previous_output

    return {
        "current_step_idx": idx + 1,
        "previous_output": next_prev,
        "results": state["results"] + [result_dict],
    }


def self_heal_node(state: DevPilotGraphState) -> Dict[str, Any]:
    """Autonomous closed-loop repair: Debugger diagnoses failure, Executor re-verifies."""
    next_heal = state["heal_count"] + 1
    last_result = state["results"][-1] if state["results"] else {}
    last_output = str(last_result.get("output", ""))

    heal_prompt = (
        f"AUTONOMOUS REPAIR CYCLE #{next_heal}:\n"
        f"Execution failed with the following traceback/error:\n{last_output}\n\n"
        f"Original task: {state['user_query']}\n"
        f"Diagnose the root cause, fix syntax or missing dependencies, and provide clean, working, verified Python code."
    )

    debugger_fn = AGENT_MAP.get("debugger", run_debugger)
    executor_fn = AGENT_MAP.get("executor", run_executor)

    debugger_fix = debugger_fn(heal_prompt, ["rag_search"], previous_output=last_output)
    debugger_fix.agent = f"debugger (self-heal #{next_heal})"

    retest_executor = executor_fn(heal_prompt, ["code_executor"], previous_output=debugger_fix.output)
    retest_executor.agent = f"executor (verify #{next_heal})"

    return {
        "heal_count": next_heal,
        "previous_output": retest_executor.output,
        "results": state["results"] + [debugger_fix.model_dump(), retest_executor.model_dump()],
    }


def route_after_plan(state: DevPilotGraphState) -> str:
    return "dispatch_step" if state["steps"] else END


def route_after_step(state: DevPilotGraphState) -> str:
    if state["current_step_idx"] < len(state["steps"]):
        return "dispatch_step"
    last_result = state["results"][-1] if state["results"] else None
    if _is_failure_output(last_result) and state["heal_count"] < state["max_self_heal_iterations"]:
        return "self_heal"
    return END


def route_after_heal(state: DevPilotGraphState) -> str:
    last_result = state["results"][-1] if state["results"] else None
    if _is_failure_output(last_result) and state["heal_count"] < state["max_self_heal_iterations"]:
        return "self_heal"
    return END


def build_orchestrator_graph():
    """Compile the LangGraph StateGraph for multi-agent planning & closed-loop self-healing."""
    builder = StateGraph(DevPilotGraphState)
    builder.add_node("planner", planner_node)
    builder.add_node("dispatch_step", dispatch_step_node)
    builder.add_node("self_heal", self_heal_node)

    builder.add_edge(START, "planner")
    builder.add_conditional_edges(
        "planner",
        route_after_plan,
        {"dispatch_step": "dispatch_step", END: END},
    )
    builder.add_conditional_edges(
        "dispatch_step",
        route_after_step,
        {"dispatch_step": "dispatch_step", "self_heal": "self_heal", END: END},
    )
    builder.add_conditional_edges(
        "self_heal",
        route_after_heal,
        {"self_heal": "self_heal", END: END},
    )
    return builder.compile()


devpilot_graph = build_orchestrator_graph()


def run_multi_agent_system(user_query: str) -> dict:
    """Orchestrate the LangGraph multi-agent StateGraph pipeline with closed-loop self-healing."""
    initial_state: DevPilotGraphState = {
        "user_query": user_query,
        "steps": [],
        "current_step_idx": 0,
        "previous_output": "",
        "results": [],
        "heal_count": 0,
        "max_self_heal_iterations": 2,
    }
    final_state = devpilot_graph.invoke(initial_state)
    results = final_state.get("results", [])

    return {
        "query": user_query,
        "steps_executed": len(results),
        "results": results,
        "final_output": results[-1]["output"] if results else "No output generated",
    }


def stream_multi_agent_system(user_query: str):
    """Stream each AgentOutput step in real time as LangGraph nodes complete."""
    initial_state: DevPilotGraphState = {
        "user_query": user_query,
        "steps": [],
        "current_step_idx": 0,
        "previous_output": "",
        "results": [],
        "heal_count": 0,
        "max_self_heal_iterations": 2,
    }
    emitted_count = 0
    for event in devpilot_graph.stream(initial_state, stream_mode="updates"):
        for node_update in event.values():
            if not isinstance(node_update, dict):
                continue
            node_results = node_update.get("results")
            if not node_results:
                continue
            # Each node passes accumulated results; emit only newly added entries
            new_entries = node_results[emitted_count:]
            for item in new_entries:
                yield item
            emitted_count = len(node_results)
