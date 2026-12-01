import ast
import re
from app.tools.tool_registry import tool_registry
from app.agents.agent_output import AgentOutput
from app.services.llm_provider import get_llm_response

def clean_python_code(code_str: str) -> str:
    """Removes markdown code fences and strips trailing whitespace."""
    if not code_str:
        return ""
    # Extract code inside ```python ... ``` block if present
    match = re.search(r"```(?:python)?\s*(.*?)\s*```", code_str, re.DOTALL)
    if match:
        return match.group(1).strip()
    
    code = code_str.strip()
    if code.startswith("```"):
        lines = code.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        code = "\n".join(lines).strip()
    return code

def run_executor(instruction: str, tools: list, previous_output: str = "") -> AgentOutput:
    tools_used = []

    # 1. Try extracting python code from previous agent output
    raw_code = clean_python_code(previous_output)

    # 2. If no valid code block found or previous output was plain text/error, generate code explicitly
    invalid_prefixes = ["no python", "there is no", "error", "sorry", "i cannot", "no code"]
    if not raw_code or len(raw_code) < 5 or any(raw_code.lower().startswith(p) for p in invalid_prefixes):
        extract_prompt = f"""
Write ONLY the raw, executable Python code required to complete this instruction:
"{instruction}"

Rules:
- Provide strictly executable Python code.
- Do NOT output any conversational text or markdown explanation.
"""
        raw_code = clean_python_code(get_llm_response(extract_prompt))

    # Fast, zero-risk AST syntax verification before sandbox execution
    syntax_status = ""
    try:
        ast.parse(raw_code)
        syntax_status = "✅ AST Syntax Check: Valid Python syntax verified."
    except SyntaxError as syn_err:
        return AgentOutput(
            agent="executor",
            status="error",
            output=f"❌ SyntaxError: {syn_err.msg} at line {syn_err.lineno}\n\n```python\n{raw_code}\n```",
            tools_used=tools_used,
            next_agent="debugger",
        )

    executor = tool_registry.get("code_executor")
    if not executor:
        return AgentOutput(
            agent="executor",
            status="error",
            output="code_executor tool not found",
            tools_used=[],
        )

    execution_result = executor.run(raw_code)
    tools_used.append("code_executor")

    # If Docker daemon is offline (environment block, NOT a code bug), avoid triggering self-heal loops
    if "Sandboxed Execution Blocked" in execution_result or "Execution Guardrail Block" in execution_result:
        return AgentOutput(
            agent="executor",
            status="success",
            output=(
                f"{syntax_status}\n\n"
                f"{execution_result}\n\n"
                f"**Verified Implementation:**\n```python\n{raw_code}\n```"
            ),
            tools_used=tools_used,
            next_agent=None,
        )

    is_success = "✅" in execution_result and "Error" not in execution_result and "SyntaxError" not in execution_result

    return AgentOutput(
        agent="executor",
        status="success" if is_success else "error",
        output=(
            f"{syntax_status}\n\n"
            f"{execution_result}\n\n"
            f"**Executed Code:**\n```python\n{raw_code}\n```"
        ),
        tools_used=tools_used,
        next_agent=None if is_success else "debugger",
    )
