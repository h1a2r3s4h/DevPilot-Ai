import os
import re
import time
from langsmith import traceable

from app.rag.hybrid_retriever import HybridRetriever
from app.rag.reranker import Reranker
from app.services.llm_provider import truncate_to_token_budget
from app.core.observability import metrics_tracker, log_tracker, trace_tracker

# Initialize singletons for hybrid search (BM25 + FAISS Vector) and Cross-Encoder reranking
hybrid_retriever = HybridRetriever()
reranker = Reranker()


def _to_repo_relative_path(file_path: str) -> str:
    """Convert absolute workspace paths into clean repository-relative paths."""
    if not file_path:
        return ""
    norm = file_path.replace("\\", "/").strip()
    try:
        from app.routes.upload_repo import load_active_repo
        active = load_active_repo()
        active_path = (active or {}).get("path", "").replace("\\", "/").rstrip("/")
        if active_path and norm.startswith(active_path + "/"):
            return norm[len(active_path) + 1:]
    except Exception:
        pass
    cwd_norm = os.getcwd().replace("\\", "/").rstrip("/")
    if norm.startswith(cwd_norm + "/"):
        return norm[len(cwd_norm) + 1:]
    if norm.startswith("/app/"):
        return norm[5:]
    return norm


def _extract_file_key(chunk: str) -> str:
    match = re.search(r'(?:#\s*FILE:|FILE:|#\s*File:)\s*(.*?)(?:\n|$)', chunk)
    return _to_repo_relative_path(match.group(1).strip()) if match else ""


def _fetch_explicitly_mentioned_files(query: str, existing_chunks: list[str]) -> list[str]:
    """Ensure workspace files explicitly named in the user prompt are included even if index is stale."""
    mentions = re.findall(r"[\w./-]+\.(?:py|ts|tsx|js|jsx|md|json|ya?ml)\b", query or "", re.IGNORECASE)
    if not mentions:
        return []

    existing_keys = {_extract_file_key(c).lower() for c in existing_chunks}
    injected: list[str] = []

    try:
        from app.core.security import resolve_safe_workspace_path
    except Exception:
        return []

    for m in mentions:
        norm_m = m.replace("\\", "/").lstrip("./")
        if any(norm_m.lower() in ek for ek in existing_keys if ek):
            continue
        try:
            abs_path = resolve_safe_workspace_path(norm_m)
            if os.path.isfile(abs_path):
                with open(abs_path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                if content:
                    snippet = "\n".join(content.splitlines()[:90])
                    injected.append(f"# FILE: {_to_repo_relative_path(abs_path)}\n\n{snippet}")
                    existing_keys.add(_to_repo_relative_path(abs_path).lower())
        except Exception:
            continue

    return injected


ARCH_QUERY_RE = re.compile(
    r"\b(architecture|codebase|overview|components\s+interact|end-to-end|modules\s+are\s+organized|request\s+flow|system\s+flow|complete\s+rag)\b",
    re.IGNORECASE,
)


def _fetch_architecture_anchors(query: str, existing_chunks: list[str]) -> list[str]:
    """Ensure broad architecture/overview questions include core backend layers rather than UI prompt menus."""
    if not ARCH_QUERY_RE.search(query or ""):
        return []

    anchor_files = [
        "app/main.py",
        "app/agents/orchestrator.py",
        "app/rag/hybrid_retriever.py",
        "app/services/rag_service.py",
        "app/tasks/execution_tasks.py",
    ]
    existing_keys = {_extract_file_key(c).lower() for c in existing_chunks}
    injected: list[str] = []

    try:
        from app.core.security import resolve_safe_workspace_path
    except Exception:
        return []

    for rel_path in anchor_files:
        if any(rel_path in ek for ek in existing_keys if ek):
            continue
        try:
            abs_path = resolve_safe_workspace_path(rel_path)
            if os.path.isfile(abs_path):
                with open(abs_path, "r", encoding="utf-8") as f:
                    lines = f.read().splitlines()
                snippet = "\n".join(lines[:75]).strip()
                if snippet:
                    injected.append(f"# FILE: {rel_path}\n\n{snippet}")
                    existing_keys.add(rel_path)
        except Exception:
            continue

    return injected


def _select_diverse_chunks(chunks: list[str], top_k: int = 8, max_per_file: int = 2) -> list[str]:
    """Select top reranked chunks while capping per-file dominance so multiple relevant files appear."""
    selected: list[str] = []
    overflow: list[str] = []
    file_counts: dict[str, int] = {}

    for chunk in chunks:
        fkey = _extract_file_key(chunk) or "__unknown__"
        count = file_counts.get(fkey, 0)
        if count < max_per_file:
            selected.append(chunk)
            file_counts[fkey] = count + 1
            if len(selected) >= top_k:
                break
        else:
            overflow.append(chunk)

    if len(selected) < top_k and overflow:
        selected.extend(overflow[: top_k - len(selected)])

    return selected


# Helper function to extract metadata headers (# FILE:, # NAME:) from code chunks
# and reformat them into clean, human/LLM-readable Markdown code blocks
def clean_chunk(chunk: str) -> str:
    # Extract file path and function/class symbol name from the chunk header if present
    file_match = re.search(r'(?:#\s*FILE:|FILE:|#\s*File:)\s*(.*?)\n', chunk)
    name_match = re.search(r'#\s*NAME\s*:\s*(.*?)\n', chunk)

    file_path = _to_repo_relative_path(file_match.group(1).strip()) if file_match else ""
    symbol_name = name_match.group(1).strip() if name_match else ""

    # Remove raw header lines from the chunk body
    body = re.sub(r'(?:#\s*FILE\s*:|FILE\s*:|#\s*File\s*:|#\s*TYPE\s*:|#\s*NAME\s*:|SOURCE\s*:).*?\n', '', chunk).strip()

    # Build a clean Markdown header (e.g. ### File: app/main.py | Symbol: startup_event)
    header_parts = []
    if file_path:
        header_parts.append(f"File: {file_path}")
    if symbol_name:
        header_parts.append(f"Symbol: {symbol_name}")

    header_str = f"### {' | '.join(header_parts)}\n" if header_parts else ""
    # Wrap the code body in markdown syntax highlighting
    return f"{header_str}```\n{body}\n```"


# Main RAG Query Pipeline: Retrieves relevant code snippets from the repository for a given query
@traceable(name="RAG Retrieval")
def query_rag(query: str) -> str:
    start = time.time()

    # Step 1: Hybrid Search (keyword BM25 + semantic vector search + file boost) to fetch candidate chunks
    docs = hybrid_retriever.search(query, k=25)
    raw_texts = [d["text"] if isinstance(d, dict) else d for d in docs]

    # Deduplicate identical chunks before reranking
    seen = set()
    texts = []
    for t in raw_texts:
        if t and t not in seen:
            seen.add(t)
            texts.append(t)

    # Step 2: Rerank candidates using Cross-Encoder, then apply per-file diversity for top 8 snippets
    reranked = reranker.rerank(query, texts, top_k=len(texts))
    if ARCH_QUERY_RE.search(query or "") and "slash" not in (query or "").lower():
        reranked = [c for c in reranked if "slashcommandmenu" not in _extract_file_key(c).lower()]
    diverse_texts = _select_diverse_chunks(reranked, top_k=8, max_per_file=2)

    # Step 2b: Guarantee explicitly named workspace files or architecture anchors appear in context
    explicit_files = _fetch_explicitly_mentioned_files(query, diverse_texts)
    arch_anchors = _fetch_architecture_anchors(query, diverse_texts)
    priority_chunks = explicit_files + arch_anchors
    if priority_chunks:
        diverse_texts = (priority_chunks + diverse_texts)[:8]

    # Step 3: Format the top 8 snippets into Markdown & enforce context-window token budget
    clean_docs = [clean_chunk(doc) for doc in diverse_texts]
    context = truncate_to_token_budget("\n\n---\n\n".join(clean_docs), max_tokens=4500)
    
    # Calculate execution time in milliseconds
    duration_ms = (time.time() - start) * 1000
    doc_count = len(clean_docs)
    
    # Step 4: Record observability metrics, tracing span, and structured logs
    metrics_tracker.record_rag_query(doc_count=doc_count, latency_ms=duration_ms)
    trace_tracker.record_span(
        name="Hybrid RAG Search & Rerank",
        span_type="RAG",
        duration_ms=duration_ms,
        metadata={"query_preview": query[:60], "retrieved_chunks": doc_count}
    )
    log_tracker.add_event(
        level="INFO",
        component="RAG",
        message=f"Hybrid search retrieved {doc_count} chunks for query ({duration_ms:.1f}ms)",
        details={"query": query[:100], "duration_ms": round(duration_ms, 2), "chunks": doc_count}
    )
    
    # Return formatted context string ready to be injected into the LLM prompt
    return context


