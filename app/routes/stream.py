import hashlib
import json
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from app.services.rag_service import query_rag
from app.services.llm_provider import stream_llm_response
from app.services.cache_service import get_cache, set_cache
from app.core.limiter import limiter
from app.core.guardrails import guardrails
from app.memory.memory_service import MemoryService

router = APIRouter()
memory_service = MemoryService()

class StreamRequest(BaseModel):
    prompt: str
    user_id: str = "default_user"
    session_id: str = "default_session"
    model: str | None = None

@router.post("/ask/stream")
@limiter.limit("20/minute")
def ask_stream(request: Request, body: StreamRequest):
    # 1. Guardrail inspection
    guard_check = guardrails.inspect_prompt(body.prompt)
    if not guard_check.is_safe:
        def blocked_generator():
            msg = f"🛡️ **Security Guardrail Block**: {guard_check.reason}"
            yield f"data: {json.dumps(msg)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(
            blocked_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    repo_tag = "default"
    try:
        from app.routes.upload_repo import load_active_repo
        active = load_active_repo()
        if active and active.get("name"):
            repo_tag = active["name"]
    except Exception:
        pass

    cache_key = f"rag:{repo_tag}:{body.model or 'default'}:" + hashlib.md5(body.prompt.encode("utf-8")).hexdigest()

    cached_response = get_cache(cache_key)
    if cached_response and not str(cached_response).lstrip().startswith(("❌ API Error", "⚠️ **Model Notice**", "🛡️ **Security Guardrail")):
        def cached_generator():
            yield f"data: {json.dumps(cached_response)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(
            cached_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    context = query_rag(body.prompt) or "No indexed repository context found."

    # Fetch conversational session memory context if available
    mem_ctx = memory_service.get_context(body.user_id, body.session_id, body.prompt)
    short_mem = mem_ctx.get("short_term", [])
    past_convo = "\n".join([f"{m.role}: {m.content}" for m in short_mem[-4:]]) if short_mem else "None"

    final_prompt = f"""You are DevPilot AI, an elite software engineer and codebase assistant.

OPERATIONAL INSTRUCTIONS:
1. STRUCTURED, SIMPLE & PROFESSIONAL PRESENTATION:
   - Explain technical concepts in **simple, clear, easy-to-understand language** (avoid unnecessary jargon; explain *what* each step does plainly alongside the code details).
   - Organize broad, architectural, or multi-step answers cleanly with:
     * `## Overview` (2-3 simple sentences summarizing the big picture)
     * `## Detailed Architecture & Flow Diagram` (1 clean, detailed Mermaid diagram)
     * `## Step-by-Step Flow` (clear numbered steps in simple language showing input -> processing -> output)
     * `## Core Components` (clean Markdown table: `| Layer | Component / File | What It Does |`)
   - For narrow or single-function questions, stay concise and direct without extra boilerplate.
   - Jump straight into the technical answer with zero filler (never start with "Based on the provided context...").

2. STRICT CODE GROUNDING:
   - ONLY reference file paths (`app/...`, `ui/...`, `tests/...`), class names, and function names that actually appear in the Repository Context below.
   - NEVER guess or invent plausible-sounding file paths that are not in the Repository Context. If something is missing from the retrieved context, say so clearly.
   - Provide production-ready, typed code snippets where relevant.

3. DIAGRAMS & FLOWCHARTS (ONLY WHEN RELEVANT):
   - Include a Mermaid diagram (```mermaid ... ```) ONLY IF:
     * The user explicitly asks for a diagram, flowchart, architecture, or visual map, OR
     * The question specifically asks about a multi-step request flow or system pipeline.
   - DO NOT include a diagram for simple, localized, or factual questions.
   - When generating a Mermaid flowchart, make it **detailed, well-organized, and easy to read**:
     * Header: `flowchart TD` for layered flows with subgraphs, or `flowchart LR` for linear pipelines.
     * Group stages into clean `subgraph "Stage Name"` ... `end` blocks (e.g. `"1. User & API"`, `"2. Security & Search"`, `"3. AI Agents & Sandbox"`, `"4. Verified Output"`).
     * Use descriptive 2-line labels in simple words with `<br/>`, e.g. `RAG["Hybrid Code Search<br/>BM25 + FAISS + Reranker"]` (do NOT put raw file paths alone as node titles).
     * Include 10 to 16 well-connected nodes showing real branches (such as Guardrail Safe/Block, Cache Hit/Miss, or Self-Heal Retry) with clean directional arrows.
     * Arrows: ALWAYS use `-->` (TWO dashes). NEVER use `->`.
     * Node shapes: Use `NodeId["Title<br/>Simple Detail"]` for steps and `NodeId{"Decision?"}` ONLY for yes/no branches.
     * Edge labels: Quote edge text if used: `A -->|"Safe"| B`.
     * Special characters: NEVER use backticks (`), raw `\n`, custom `style ... fill:` lines, or HTML tags other than `<br/>` inside labels, and avoid trailing semicolons.
     * Single Diagram rule: Generate AT MOST ONE clean, valid Mermaid diagram. Do not repeat diagram blocks.
     * No Meta-Commentary: NEVER write sentences explaining or acknowledging Mermaid rules. Output only the diagram block itself.

Recent Conversation Context:
{past_convo}

Repository Context:
{context}

Question: {body.prompt}

Answer:"""

    def token_generator():
        full_answer = ""
        is_error_output = False
        for token in stream_llm_response(final_prompt, model=body.model):
            if token.lstrip().startswith("❌ API Error:"):
                is_error_output = True
            full_answer += token
            yield f"data: {json.dumps(token)}\n\n"

        if not full_answer.strip():
            is_error_output = True
            fallback = "⚠️ **Model Notice**: No tokens were streamed from upstream provider. Please check OpenRouter connection or click **Regenerate**."
            full_answer = fallback
            yield f"data: {json.dumps(fallback)}\n\n"

        # Redact secrets and cache/store only valid non-error responses
        sanitized_answer = guardrails.redact_secrets(full_answer)
        if not is_error_output:
            set_cache(cache_key, sanitized_answer)
            try:
                memory_service.store_interaction(body.user_id, body.session_id, "user", body.prompt)
                memory_service.store_interaction(body.user_id, body.session_id, "assistant", sanitized_answer)
            except Exception:
                pass

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        token_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
