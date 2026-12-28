import os
import time
from langsmith import traceable
from dotenv import load_dotenv
load_dotenv()

from openai import OpenAI
from app.config.settings import settings
from app.core.observability import metrics_tracker, log_tracker, trace_tracker

# OpenRouter is optional, just like the other providers. Offline tools, schema
# imports and evaluations must not require credentials for an LLM API.
_openrouter_key = os.getenv("OPENROUTER_API_KEY") or settings.OPENROUTER_API_KEY
client = (
    OpenAI(
        api_key=_openrouter_key,
        base_url="https://openrouter.ai/api/v1",
        timeout=35.0,
    )
    if _openrouter_key
    else None
)

# Optional direct ultra-fast provider clients (activated automatically when env keys are set)
_groq_client = (
    OpenAI(
        api_key=os.getenv("GROQ_API_KEY") or settings.GROQ_API_KEY,
        base_url="https://api.groq.com/openai/v1",
        timeout=25.0,
    )
    if (os.getenv("GROQ_API_KEY") or settings.GROQ_API_KEY)
    else None
)
_gemini_client = (
    OpenAI(
        api_key=os.getenv("GEMINI_API_KEY") or settings.GEMINI_API_KEY,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        timeout=30.0,
    )
    if (os.getenv("GEMINI_API_KEY") or settings.GEMINI_API_KEY)
    else None
)
_openai_direct_client = (
    OpenAI(
        api_key=os.getenv("OPENAI_API_KEY") or settings.OPENAI_API_KEY,
        timeout=30.0,
    )
    if (os.getenv("OPENAI_API_KEY") or settings.OPENAI_API_KEY)
    else None
)

# Verified fast free fallback on OpenRouter (~1s latency) when primary model hits quota/rate limit
FAST_FREE_FALLBACK_MODEL = "nvidia/nemotron-3.5-lightning:free"


def get_default_fast_model() -> str:
    """Return the lowest-latency configured model slug across enabled inference providers."""
    override = (os.getenv("DEFAULT_FAST_MODEL") or settings.DEFAULT_FAST_MODEL or "").strip()
    if override:
        return override
    if _groq_client is not None:
        return "groq/llama-3.3-70b-versatile"
    if _gemini_client is not None:
        return "gemini/gemini-2.5-flash-lite"
    if _openai_direct_client is not None:
        return "openai-direct/gpt-4o-mini"
    return "google/gemini-2.5-flash-lite"


def resolve_client_and_model(requested_model: str | None = None) -> tuple[OpenAI | None, str]:
    """Route a model slug cleanly to Groq, Gemini Direct, OpenAI Direct, or OpenRouter."""
    raw = (requested_model or "").strip() or get_default_fast_model()

    if raw.startswith("groq/"):
        if _groq_client is not None:
            return _groq_client, raw.removeprefix("groq/")
        # Fallback transparently to OpenRouter Llama 3.3 70B if GROQ_API_KEY is unset
        return client, "meta-llama/llama-3.3-70b-instruct"

    if raw.startswith("gemini/"):
        if _gemini_client is not None:
            return _gemini_client, raw.removeprefix("gemini/")
        return client, "google/gemini-2.5-flash-lite"

    if raw.startswith("openai-direct/"):
        if _openai_direct_client is not None:
            return _openai_direct_client, raw.removeprefix("openai-direct/")
        return client, "openai/gpt-4o-mini"

    return client, raw

SYSTEM_PROMPT = """You are DevPilot AI, an elite software engineer and codebase assistant.
You analyze real-world codebases with context-aware precision.

Core Operational Rules:
- Answer ONLY what the user asked. Keep answers focused, proportional, and directly relevant to the question.
- Explain clearly in simple, plain language while keeping responses structured with Markdown `##` section headings, component tables, and concise numbered steps.
- Never use robotic preambles (e.g. NEVER start with "Based on the provided repository context...").
- ONLY include a Mermaid flowchart when explicitly requested (e.g. "draw a diagram", "show flowchart", "architecture map") or when explaining multi-step system workflows where a visual diagram is genuinely needed.
- When generating Mermaid diagrams, use detailed `flowchart TD` or `flowchart LR` with `subgraph "Stage"` groups, 10-16 nodes using 2-line simple labels `NodeId["Title<br/>Simple Detail"]`, '-->' arrows (never '->'), quoted edge labels `-->|"Safe"|`, and zero meta-commentary.
- Ground all code explanations with exact file paths (`app/...`, `ui/...`) present in the retrieved repository context; never invent file names.
- Ensure all generated code is production-ready, typed, and fully self-contained.
"""

@traceable(name="LLM Generation")
def get_llm_response(prompt: str, model: str | None = None) -> str:
    start = time.time()
    est_tokens = len(prompt.split()) + 150
    active_client, chosen_model = resolve_client_and_model(model)
    try:
        if active_client is None:
            raise RuntimeError("No credentials configured for the selected LLM provider. Configure its API key or choose a configured provider.")
        response = active_client.chat.completions.create(
            model=chosen_model,
            max_tokens=4096,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
        )
        duration_ms = (time.time() - start) * 1000
        msg = response.choices[0].message
        content = msg.content or getattr(msg, "reasoning", None) or ""
        est_resp_tokens = len(content.split()) if content else 0
        total_tokens = est_tokens + est_resp_tokens
        
        metrics_tracker.record_llm_call(tokens_estimated=total_tokens, is_error=False)
        trace_tracker.record_span(
            name=f"LLM Completion ({chosen_model})",
            span_type="LLM",
            duration_ms=duration_ms,
            status="SUCCESS",
            metadata={"estimated_tokens": total_tokens, "model": chosen_model}
        )
        log_tracker.add_event(
            level="INFO",
            component="LLM",
            message=f"LLM completion ({chosen_model}) completed in {duration_ms:.1f}ms (~{total_tokens} tokens)",
            details={"duration_ms": round(duration_ms, 2), "estimated_tokens": total_tokens, "model": chosen_model}
        )
        return content
    except Exception as e:
        if client is not None and chosen_model != FAST_FREE_FALLBACK_MODEL:
            log_tracker.add_event(
                level="WARN",
                component="LLM",
                message=f"Primary model ({chosen_model}) failed ({e}); retrying fast fallback ({FAST_FREE_FALLBACK_MODEL}).",
                details={"failed_model": chosen_model, "fallback": FAST_FREE_FALLBACK_MODEL}
            )
            try:
                fb_resp = client.chat.completions.create(
                    model=FAST_FREE_FALLBACK_MODEL,
                    max_tokens=4096,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.3,
                )
                fb_msg = fb_resp.choices[0].message
                fb_content = fb_msg.content or getattr(fb_msg, "reasoning", None) or ""
                if fb_content:
                    metrics_tracker.record_llm_call(tokens_estimated=est_tokens + len(fb_content.split()), is_error=False)
                    return fb_content
            except Exception:
                pass
        duration_ms = (time.time() - start) * 1000
        metrics_tracker.record_llm_call(tokens_estimated=est_tokens, is_error=True)
        trace_tracker.record_span(
            name=f"LLM Completion (Error - {chosen_model})",
            span_type="LLM",
            duration_ms=duration_ms,
            status="ERROR",
            metadata={"error": str(e), "model": chosen_model}
        )
        log_tracker.add_event(
            level="ERROR",
            component="LLM",
            message=f"LLM request failed ({chosen_model}): {e}",
            details={"error": str(e), "model": chosen_model}
        )
        print(f"\n[LLM Error] API request failed: {e}\n")
        return None

def stream_llm_response(prompt: str, model: str | None = None):
    start = time.time()
    est_tokens = len(prompt.split()) + 150
    chunks_count = 0
    generated_text = ""
    active_client, chosen_model = resolve_client_and_model(model)
    try:
        if active_client is None:
            raise RuntimeError("No credentials configured for the selected LLM provider. Configure its API key or choose a configured provider.")
        response = active_client.chat.completions.create(
            model=chosen_model,
            max_tokens=4096,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
            stream=True,
        )
        for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                chunks_count += 1
                generated_text += delta.content
                yield delta.content

        # If reasoning model consumed tokens without emitting content in stream, fallback to direct completion
        if chunks_count == 0:
            direct_reply = get_llm_response(prompt, model=chosen_model)
            if direct_reply:
                yield direct_reply
                
        duration_ms = (time.time() - start) * 1000
        est_resp_tokens = len(generated_text.split())
        total_tokens = est_tokens + est_resp_tokens
        
        metrics_tracker.record_llm_call(tokens_estimated=total_tokens, is_error=False)
        trace_tracker.record_span(
            name=f"LLM Streaming ({chosen_model})",
            span_type="LLM",
            duration_ms=duration_ms,
            status="SUCCESS",
            metadata={"chunks_yielded": chunks_count, "estimated_tokens": total_tokens, "model": chosen_model}
        )
        log_tracker.add_event(
            level="INFO",
            component="LLM",
            message=f"LLM Stream ({chosen_model}) completed ({chunks_count} chunks, {duration_ms:.1f}ms, ~{total_tokens} tokens)",
            details={"duration_ms": round(duration_ms, 2), "chunks": chunks_count, "tokens": total_tokens, "model": chosen_model}
        )
    except Exception as e:
        if client is not None and chunks_count == 0 and chosen_model != FAST_FREE_FALLBACK_MODEL:
            log_tracker.add_event(
                level="WARN",
                component="LLM",
                message=f"Stream primary ({chosen_model}) failed ({e}); falling back to {FAST_FREE_FALLBACK_MODEL}.",
                details={"failed_model": chosen_model, "fallback": FAST_FREE_FALLBACK_MODEL}
            )
            fallback_reply = get_llm_response(prompt, model=FAST_FREE_FALLBACK_MODEL)
            if fallback_reply:
                yield fallback_reply
                return

        duration_ms = (time.time() - start) * 1000
        metrics_tracker.record_llm_call(tokens_estimated=est_tokens, is_error=True)
        trace_tracker.record_span(
            name=f"LLM Stream (Error - {chosen_model})",
            span_type="LLM",
            duration_ms=duration_ms,
            status="ERROR",
            metadata={"error": str(e), "model": chosen_model}
        )
        log_tracker.add_event(
            level="ERROR",
            component="LLM",
            message=f"LLM API Stream failed ({chosen_model}): {e}",
            details={"error": str(e), "model": chosen_model}
        )
        print(f"\n[LLM Stream Error] API stream failed: {e}\n")
        yield f"\n❌ API Error: {e}\n"


def estimate_token_count(text: str) -> int:
    """Fast deterministic token approximation (~4 chars per token for code/English)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def truncate_to_token_budget(text: str, max_tokens: int = 6000) -> str:
    """Truncate prompt or retrieved context safely to stay within context-window token budgets."""
    if not text or max_tokens <= 0:
        return ""
    if estimate_token_count(text) <= max_tokens:
        return text
    max_chars = max_tokens * 4
    return text[:max_chars].rstrip() + "\n\n...[truncated to fit context token budget]"


@traceable(name="LLM Native Tool Calling")
def run_llm_with_tools(
    prompt: str,
    allowed_tools: list[str] | None = None,
    model: str | None = None,
    max_iterations: int = 4,
    llm_client=None,
) -> tuple[str | None, list[str]]:
    """Execute an OpenAI-native function-calling ReAct loop against registered DevPilot tools.

    Returns (final_content, tools_executed). Returns (None, tools_executed) if upstream
    provider rejects native tool calling so callers can safely fall back.
    """
    from app.tools.tool_registry import tool_registry

    if llm_client is not None:
        active_client = llm_client
        chosen_model = model or get_default_fast_model()
    else:
        active_client, chosen_model = resolve_client_and_model(model)
    tool_schemas = tool_registry.to_openai_tools(allowed_tools)
    executed_tools: list[str] = []

    if not tool_schemas:
        return get_llm_response(prompt, model=chosen_model), executed_tools

    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": truncate_to_token_budget(prompt, max_tokens=8000)},
    ]

    for _ in range(max_iterations):
        start = time.time()
        try:
            if active_client is None:
                raise RuntimeError("No credentials configured for the selected LLM provider. Configure its API key or choose a configured provider.")
            response = active_client.chat.completions.create(
                model=chosen_model,
                max_tokens=4096,
                messages=messages,
                tools=tool_schemas,
                tool_choice="auto",
                temperature=0.2,
            )
            duration_ms = (time.time() - start) * 1000
            msg = response.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None) or []

            metrics_tracker.record_llm_call(
                tokens_estimated=estimate_token_count(str(messages)) + 150,
                is_error=False,
            )

            if not tool_calls:
                return getattr(msg, "content", None), executed_tools

            assistant_msg = {
                "role": "assistant",
                "content": getattr(msg, "content", None) or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ],
            }
            messages.append(assistant_msg)

            for tc in tool_calls:
                fn_name = tc.function.name
                fn_args = tc.function.arguments
                tool_start = time.time()
                tool_output = tool_registry.execute_tool_call(fn_name, fn_args)
                tool_ms = (time.time() - tool_start) * 1000

                if fn_name not in executed_tools:
                    executed_tools.append(fn_name)

                trace_tracker.record_span(
                    name=f"Tool Call ({fn_name})",
                    span_type="AGENT",
                    duration_ms=tool_ms,
                    status="SUCCESS",
                    metadata={"tool": fn_name, "args_preview": str(fn_args)[:120]},
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": truncate_to_token_budget(tool_output, max_tokens=3000),
                    }
                )
        except Exception as e:
            duration_ms = (time.time() - start) * 1000
            metrics_tracker.record_llm_call(tokens_estimated=150, is_error=True)
            log_tracker.add_event(
                level="WARN",
                component="LLM",
                message=f"Native tool calling fallback triggered ({chosen_model}): {e}",
                details={"model": chosen_model, "error": str(e)},
            )
            return None, executed_tools

    # Exhausted max tool-call iterations; ask LLM for final synthesis without further tool calls
    return get_llm_response(
        f"{prompt}\n\nExecuted Tools: {executed_tools}\nSynthesize final answer cleanly.",
        model=chosen_model,
    ), executed_tools




