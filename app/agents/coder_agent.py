from crewai import Agent
from app.services.crewai_llm import CustomLLM
from app.tools.tool_registry import tool_registry
from app.agents.agent_output import AgentOutput
from app.services.llm_provider import get_llm_response, run_llm_with_tools

def create_coder_agent():
    return Agent(
        role="Senior Python Developer",
        goal="Write clean, production-ready code",
        backstory="Expert Python engineer specializing in FastAPI and AI systems",
        llm=CustomLLM(model="openrouter/custom"),
        verbose=True,
    )

def run_coder(instruction: str, tools: list) -> AgentOutput:
    context = ""
    tools_used = []

    # 1. Try native OpenAI function calling when tools are requested
    valid_tools = [t for t in tools if tool_registry.get(t)]
    if valid_tools:
        tool_prompt = f"""You are a Principal Software Architect and Senior Production Engineer.
Use your available tools (`{', '.join(valid_tools)}`) when needed to inspect codebase context or external documentation before writing your final solution.

Engineering Task:
{instruction}

Rules for Professional Output:
1. Provide a concise technical overview and architectural rationale.
2. Where multi-step workflows or architecture are involved, ALWAYS include a Mermaid flowchart inside ```mermaid ... ```.
3. ALWAYS include complete, production-ready, clean Python code inside ```python ``` blocks with strict type hints and docstrings.
4. Organize into clear Markdown headings (## Architectural Design, ## Implementation, ## Verification & Edge Cases).
5. Reference exact target files and module dependencies.
"""
        native_output, native_tools_used = run_llm_with_tools(
            tool_prompt, allowed_tools=valid_tools
        )
        if native_output:
            return AgentOutput(
                agent="coder",
                status="success",
                output=native_output,
                tools_used=native_tools_used or valid_tools,
                next_agent="reviewer",
            )

    # 2. Deterministic fallback: pre-fetch tool outputs and invoke direct completion
    for tool_name in tools:
        tool = tool_registry.get(tool_name)
        if tool:
            result = tool.run(instruction)
            context += f"\n[{tool_name}]:\n{result}\n"
            tools_used.append(tool_name)

    prompt = f"""You are a Principal Software Architect and Senior Production Engineer.

Repository Context:
{context}

Engineering Task:
{instruction}

Rules for Professional Output:
1. Provide a concise technical overview and architectural rationale.
2. Where multi-step workflows or architecture are involved, ALWAYS include a Mermaid flowchart inside ```mermaid ... ```.
3. ALWAYS include complete, production-ready, clean Python code inside ```python ``` blocks with strict type hints and docstrings.
4. Organize into clear Markdown headings (## Architectural Design, ## Implementation, ## Verification & Edge Cases).
5. Reference exact target files and module dependencies.

Technical Response:
"""
    output = get_llm_response(prompt) or "⚠️ Coder agent received an empty response from the upstream LLM provider. Please retry or switch models."
    return AgentOutput(
        agent="coder",
        status="success" if not output.startswith("⚠️") else "error",
        output=output,
        tools_used=tools_used,
        next_agent="reviewer"
    )