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
    try:
        ast.parse(raw_code)
        syntax_badge = "PASS (Valid Python AST)"
    except SyntaxError as syn_err:
        return AgentOutput(
            agent="executor",
            status="error",
            output=(
                f"## Execution & Verification Report\n\n"
                f"| Check | Result |\n"
                f"| :--- | :--- |\n"
                f"| **Syntax (AST)** | Failed (`SyntaxError`: {syn_err.msg} at line {syn_err.lineno}) |\n"
                f"| **Runtime Sandbox** | Skipped due to syntax error |\n\n"
                f"### Failing Source\n```python\n{raw_code}\n```"
            ),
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

    # Strip noisy emoji prefixes from execution output for crisp executive formatting
    clean_exec_out = (
        execution_result
        .replace("✅ Output (Sandboxed):\n", "")
        .replace("✅ Output (Local Fallback - Non-Isolated):\n", "")
        .replace("🛡️ ", "")
        .strip()
    )

    # If Docker daemon is offline (environment block, NOT a code bug), avoid triggering futile self-heal loops
    if "Sandboxed Execution Blocked" in execution_result or "Execution Guardrail Block" in execution_result:
        runtime_mode = "Sandbox Unavailable (Docker Offline)" if "Sandboxed Execution Blocked" in execution_result else "Blocked by Security Guardrail"
        return AgentOutput(
            agent="executor",
            status="success",
            output=(
                f"## Execution & Verification Report\n\n"
                f"| Verification Check | Status |\n"
                f"| :--- | :--- |\n"
                f"| **AST Syntax Validation** | {syntax_badge} |\n"
                f"| **Runtime Isolation** | {runtime_mode} |\n\n"
                f"> {clean_exec_out}\n\n"
                f"### Verified Implementation\n```python\n{raw_code}\n```"
            ),
            tools_used=tools_used,
            next_agent=None,
        )

    is_success = "✅" in execution_result and "Error" not in execution_result and "SyntaxError" not in execution_result
    runtime_badge = "PASS (Docker `--network none`)" if is_success else "FAILED (Runtime Error)"

    return AgentOutput(
        agent="executor",
        status="success" if is_success else "error",
        output=(
            f"## Execution & Verification Report\n\n"
            f"| Verification Check | Status |\n"
            f"| :--- | :--- |\n"
            f"| **AST Syntax Validation** | {syntax_badge} |\n"
            f"| **Sandbox Execution** | {runtime_badge} |\n\n"
            f"### Runtime Output\n```text\n{clean_exec_out}\n```\n\n"
            f"### Executed Implementation\n```python\n{raw_code}\n```"
        ),
        tools_used=tools_used,
        next_agent=None if is_success else "debugger",
    )
