from crewai import Agent
from app.services.crewai_llm import CustomLLM
from app.tools.tool_registry import tool_registry
from app.services.llm_provider import resolve_client_and_model, get_default_fast_model
import json
import instructor
from functools import lru_cache
from pydantic import BaseModel, Field
from typing import List, Literal

class PlanStep(BaseModel):
    agent: Literal["coder", "reviewer", "debugger", "executor"] = Field(
        ..., 
        description="The agent assigned to this step: 'coder', 'reviewer', 'debugger', or 'executor'."
    )
    tools: List[Literal["rag_search", "code_executor", "web_search", "memory_search"]] = Field(
        default_factory=list,
        description="The tools available for this step. Options: 'rag_search', 'code_executor', 'web_search', 'memory_search'."
    )
    instruction: str = Field(
        ...,
        description="Specific clear instruction for this agent to follow."
    )

class ExecutionPlan(BaseModel):
    steps: List[PlanStep] = Field(
        ...,
        min_length=1,
        description="The sequence of execution steps to accomplish the task."
    )

# Wrap a configured provider only when planning is requested. Schema imports and
# deterministic offline evaluations do not need any inference credentials.
@lru_cache(maxsize=4)
def _get_instructor_client(client):
    return instructor.from_openai(client, mode=instructor.Mode.JSON)

def create_planner_agent():
    return Agent(
        role="Senior Software Architect",
        goal="Break down user requests into execution plans",
        backstory="Expert in planning software tasks and routing work between agents",
        llm=CustomLLM(model="openrouter/custom"),
        verbose=True,
    )


def plan_task(user_query: str) -> dict:
    tools_desc = tool_registry.describe()

    prompt = f"""
You are a Senior Software Architect.

Your job is to create a multi-agent execution plan.

Available tools:
{tools_desc}

Available agents:
- coder: finds code, explains implementation, writes code
- reviewer: reviews code quality and architecture
- debugger: finds bugs, security issues, edge cases
- executor: generates the final answer

Routing Rules:

1. If user wants explanation:
   coder -> executor

2. If user wants bug analysis:
   coder -> debugger -> executor

3. If user wants code review:
   coder -> reviewer -> executor

4. If user wants refactoring:
   coder -> reviewer -> debugger -> executor

5. For repository questions:
   always use rag_search

6. For external library/framework docs:
   include web_search

7. Every plan MUST end with executor

Few-Shot Examples:

Example 1:
User Request: "How does hybrid search combine BM25 and FAISS in this repo?"
Plan:
{{
  "steps": [
    {{"agent": "coder", "tools": ["rag_search"], "instruction": "Locate HybridRetriever and inspect RRF scoring logic in app/rag/hybrid_retriever.py"}},
    {{"agent": "executor", "tools": [], "instruction": "Summarize how BM25 and FAISS scores are merged via Reciprocal Rank Fusion."}}
  ]
}}

Example 2:
User Request: "Find potential bugs or security issues in diff_route.py and propose a fix."
Plan:
{{
  "steps": [
    {{"agent": "coder", "tools": ["rag_search"], "instruction": "Retrieve app/routes/diff_route.py implementation"}},
    {{"agent": "debugger", "tools": ["rag_search"], "instruction": "Audit diff_route.py for path traversal, secrets exposure, and error handling edge cases"}},
    {{"agent": "executor", "tools": ["code_executor"], "instruction": "Run verification snippet on path safety logic and present final verified fix."}}
  ]
}}

Example 3:
User Request: "Write a rate-limited FastAPI middleware using latest slowapi docs and test it."
Plan:
{{
  "steps": [
    {{"agent": "coder", "tools": ["rag_search", "web_search"], "instruction": "Check existing limiter setup and latest slowapi best practices, then write middleware."}},
    {{"agent": "reviewer", "tools": [], "instruction": "Review code quality, error handling, and async safety."}},
    {{"agent": "executor", "tools": ["code_executor"], "instruction": "Execute smoke test in isolated Docker sandbox and deliver verified result."}}
  ]
}}

User Request:
"{user_query}"
"""

    try:
        # Enforce structured output matching ExecutionPlan schema on fastest active inference provider
        active_client, active_model = resolve_client_and_model(get_default_fast_model())
        if active_client is None:
            raise RuntimeError("No credentials configured for the selected LLM provider")
        active_instructor = _get_instructor_client(active_client)
        plan: ExecutionPlan = active_instructor.chat.completions.create(
            model=active_model,
            response_model=ExecutionPlan,
            messages=[
                {"role": "user", "content": prompt}
            ],
            temperature=0.2,
            max_retries=1
        )
        if not plan.steps:
            raise ValueError("Model returned empty execution plan steps")
        return plan.model_dump()
    except Exception as e:
        print(f"\n[Planner Error] Instructor parsing failed, using fallback plan: {e}\n")
        return {
            "steps": [
                {
                    "agent": "coder",
                    "tools": ["rag_search"],
                    "instruction": user_query,
                },
                {
                    "agent": "executor",
                    "tools": [],
                    "instruction": "Generate final answer",
                },
            ]
        }