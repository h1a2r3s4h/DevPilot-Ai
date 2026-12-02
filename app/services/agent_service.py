import requests
import os
from dotenv import load_dotenv
from app.memory.memory_service import MemoryService
from app.services.llm_provider import get_llm_response

load_dotenv()

memory_service = MemoryService()


def ask_llm(user_id: str, session_id: str, user_query: str, model: str | None = None):
    # 🔥 1. GET MEMORY CONTEXT
    memory_context = memory_service.get_context(
        user_id=user_id,
        session_id=session_id,
        query=user_query
    )

    short_mem = memory_context["short_term"]
    long_mem = memory_context["long_term"]

    # 🔥 2. FORMAT MEMORY
    short_text = "\n".join([m.content for m in short_mem])

    long_text = "\n".join([
        m["text"] for m in long_mem
    ])

    # 🔥 3. BUILD ENHANCED PROMPT
    enhanced_prompt = f"""
You are an AI developer assistant.

Previous conversation:
{short_text}

Relevant past knowledge:
{long_text}

User Query:
{user_query}
"""

    try:
        output = get_llm_response(enhanced_prompt, model=model)
        if not output:
            return {"error": "Upstream LLM returned empty response."}

        # 🔥 4. STORE MEMORY
        memory_service.store_interaction(user_id, session_id, "user", user_query)
        memory_service.store_interaction(user_id, session_id, "assistant", output)

        return output

    except Exception as e:
        return {"error": str(e)}