from fastapi import APIRouter
from pydantic import BaseModel
from app.services.rag_service import query_rag
from app.services.agent_service import ask_llm
from app.core.guardrails import guardrails

router = APIRouter()


class PromptRequest(BaseModel):
    prompt: str
    user_id: str = "default_user"
    session_id: str = "default_session"
    model: str | None = None


@router.post("/ask")
def ask_question(request: PromptRequest):
    # 1. Inspect prompt for safety & injection attacks
    guard_check = guardrails.inspect_prompt(request.prompt)
    if not guard_check.is_safe:
        return {
            "response": f"🛡️ **Security Guardrail**: {guard_check.reason}"
        }

    context = query_rag(
        request.prompt
    ) or "No indexed repository context found."

    final_prompt = f"""You are DevPilot AI, an elite software engineer and codebase assistant.

OPERATIONAL INSTRUCTIONS:
1. STRUCTURED, SIMPLE & PROFESSIONAL PRESENTATION:
   - Explain concepts in **simple, clear, easy-to-understand language** (explain *what* each part does plainly alongside exact code references).
   - For architectural or multi-step questions, organize with `## Overview`, `## Detailed Architecture & Flow Diagram`, `## Step-by-Step Flow`, and `## Core Components` (`| Layer | Component / File | What It Does |`).
   - For narrow or single-function questions, stay concise and direct.
   - Jump straight to the technical answer without robotic filler.

2. STRICT CODE GROUNDING:
   - ONLY reference file paths (`app/...`, `ui/...`, `tests/...`), class names, and function names that actually appear in the Repository Context below.
   - NEVER guess or invent file names not present in the Repository Context.
   - Provide clean, typed code snippets where relevant.

3. DIAGRAMS & FLOWCHARTS (ONLY WHEN RELEVANT):
   - Include a Mermaid diagram (```mermaid ... ```) ONLY IF:
     * The user explicitly asks for a diagram, flowchart, architecture, or visual map, OR
     * The question is specifically about a multi-step pipeline or system interaction.
   - DO NOT include a diagram for simple, localized, or factual questions.
   - When generating a Mermaid flowchart, make it **detailed, well-organized, and easy to read**:
     * Header: `flowchart TD` for layered flows with subgraphs, or `flowchart LR` for linear pipelines.
     * Group stages into clean `subgraph "Stage Name"` ... `end` blocks.
     * Use descriptive 2-line labels in simple words with `<br/>`, e.g. `RAG["Hybrid Code Search<br/>BM25 + FAISS + Reranker"]` (avoid raw file paths alone as node titles).
     * Include 10 to 16 well-connected nodes showing real branches (Guardrail Safe/Block, Cache Hit/Miss, Self-Heal Retry) with clean directional arrows.
     * Arrows: ALWAYS use `-->` (TWO dashes). NEVER use `->`.
     * Node shapes: Use `NodeId["Title<br/>Simple Detail"]` for steps and `NodeId{"Decision?"}` ONLY for yes/no decisions.
     * Edge labels: Quote edge text if used: `A -->|"Safe"| B`.
     * Special characters: NEVER use backticks (`), raw newlines, custom `style ... fill:` lines, or HTML tags other than `<br/>` inside labels, and avoid trailing semicolons.
     * Single Diagram rule: Generate AT MOST ONE clean, valid Mermaid diagram. Do not repeat diagram blocks.
     * No Meta-Commentary: NEVER write sentences explaining or acknowledging Mermaid rules. Output only the diagram block itself.

Repository Context:
{context}

Question: {request.prompt}

Answer:"""

    result = ask_llm(
        request.user_id,
        request.session_id,
        final_prompt,
        model=request.model
    )

    # 2. Redact sensitive credentials if any leaked in answer
    sanitized_response = guardrails.redact_secrets(str(result))

    return {
        "response": sanitized_response
    }
