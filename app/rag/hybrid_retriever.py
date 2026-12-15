import os
import re
from app.rag.bm25_retriever import BM25Retriever
from app.rag.retriever import Retriever
from app.services.cache_service import get_cache, set_cache

FILE_MENTION_RE = re.compile(r"[\w./-]+\.(?:py|ts|tsx|js|jsx|md|json|ya?ml|css|html)\b", re.IGNORECASE)

# HybridRetriever combines two search methods for best accuracy:
# 1. BM25 (Keyword Search): Finds exact text/variable matches.
# 2. FAISS Vector Search (Semantic Search): Finds code with similar meaning even if exact words differ.
class HybridRetriever:

    def __init__(self):
        # Initialize keyword searcher (BM25) and vector searcher (FAISS)
        self.bm25 = BM25Retriever()
        self.vector = Retriever()

        # If vector store already has existing documents loaded, sync them to BM25
        if hasattr(self.vector.store, "texts") and self.vector.store.texts:
            self.bm25.add_documents(self.vector.store.texts)

    def _cache_namespace(self) -> str:
        """Build a repo- and index-size-aware cache namespace to prevent stale cross-repo hits."""
        repo_tag = "default"
        try:
            from app.routes.upload_repo import load_active_repo
            active = load_active_repo()
            if active and active.get("name"):
                repo_tag = active["name"]
        except Exception:
            pass
        return f"{repo_tag}:{len(self.vector.store.texts)}"

    def _find_explicit_file_matches(self, query: str, max_per_file: int = 3) -> list[dict]:
        """Boost chunks from files explicitly named in the user query."""
        mentions = FILE_MENTION_RE.findall(query or "")
        if not mentions or not self.vector.store.texts:
            return []

        normalized_mentions = [m.replace("\\", "/").lstrip("./").lower() for m in mentions]
        matched: list[dict] = []
        counts_per_file: dict[str, int] = {}

        texts = self.vector.store.texts
        metas = self.vector.store.metadata if len(self.vector.store.metadata) == len(texts) else [{}] * len(texts)

        for text, meta in zip(texts, metas):
            meta_dict = meta if isinstance(meta, dict) else {}
            path_str = str(meta_dict.get("path") or meta_dict.get("source") or "").replace("\\", "/").lower()
            header_line = text.splitlines()[0].replace("\\", "/").lower() if text else ""
            haystack = f"{path_str} {header_line}"

            for mention in normalized_mentions:
                base_name = os.path.basename(mention)
                if mention in haystack or (base_name and f"/{base_name}" in haystack) or path_str.endswith(base_name):
                    key = path_str or base_name
                    if counts_per_file.get(key, 0) < max_per_file:
                        counts_per_file[key] = counts_per_file.get(key, 0) + 1
                        matched.append({"text": text, "metadata": meta_dict or {"source": base_name}})
                    break

        return matched

    # Add new code chunks and their metadata to both keyword (BM25) and vector (FAISS) stores
    def add_documents(
        self,
        chunks,
        metadatas=None
    ):
        self.bm25.add_documents(chunks)
        self.vector.add_documents(
            chunks,
            metadatas
        )

    def clear(self):
        self.bm25.clear()
        self.vector.clear()

    def switch_repo(self, repo_id: str) -> bool:
        """Attempts to load a cached pre-built index for the repository.
        If found, syncs both FAISS and BM25 and returns True.
        """
        loaded = self.vector.store.load_for_repo(repo_id)
        if loaded:
            self.bm25.clear()
            if self.vector.store.texts:
                self.bm25.add_documents(self.vector.store.texts)
            return True
        return False

    def persist_repo(self, repo_id: str):
        """Saves active index into persistent per-repo storage."""
        self.vector.store.save_for_repo(repo_id)

    # Alias for search()
    def retrieve(
        self,
        query,
        k=15
    ):
        return self.search(query, k)

    # Hybrid Search using Reciprocal Rank Fusion (RRF) algorithm
    def search(
        self,
        query,
        k=15,
        rrf_k=60
    ):
        # 1. Check cache to return instant results if this exact query was searched recently
        cache_key = f"search:{self._cache_namespace()}:{query}"
        cached_results = get_cache(cache_key)
        if cached_results:
            return cached_results

        # Fast exit if store is completely empty
        if not self.vector.store.texts and not self.bm25.documents:
            return []

        # 2. Fetch top-k keyword search results (BM25)
        bm25_results = self.bm25.search(
            query,
            k
        )

        # 3. Fetch top-k vector search results (FAISS), degrading gracefully to BM25 if embedding model is unavailable
        try:
            vector_results = self.vector.retrieve(
                query,
                k
            )
        except Exception as e:
            print(f"[HybridRetriever Fallback] Vector retrieval unavailable ({e}), continuing with BM25 only.")
            vector_results = []

        # 4. Boost chunks from files explicitly referenced in the query
        explicit_matches = self._find_explicit_file_matches(query)

        doc_map = {}
        rrf_scores = {}

        for rank, item in enumerate(explicit_matches):
            doc = item.get("text", "")
            if not doc:
                continue
            if doc not in doc_map:
                doc_map[doc] = item
                rrf_scores[doc] = 0.0
            rrf_scores[doc] += 2.0 / (rrf_k + rank + 1)

        # 5. Calculate RRF Score for BM25 keyword results
        # Formula: score += 1 / (60 + rank)
        for rank, (doc, score) in enumerate(bm25_results):
            if not doc:
                continue
            if doc not in doc_map:
                doc_map[doc] = {
                    "text": doc,
                    "metadata": {"source": "bm25"}
                }
                rrf_scores[doc] = 0.0
            rrf_scores[doc] += 1.0 / (rrf_k + rank + 1)

        # 6. Calculate RRF Score for FAISS vector results and merge
        for rank, item in enumerate(vector_results):
            doc = item.get("text", "")
            if not doc:
                continue
            if doc not in doc_map:
                doc_map[doc] = item
                rrf_scores[doc] = 0.0
            else:
                # Prefer vector item metadata if it has detailed source paths
                if doc_map[doc].get("metadata", {}).get("source") == "bm25":
                    doc_map[doc] = item
            rrf_scores[doc] += 1.0 / (rrf_k + rank + 1)

        # 7. Sort all results by highest total RRF score
        sorted_docs = sorted(rrf_scores.keys(), key=lambda d: rrf_scores[d], reverse=True)
        final_results = [doc_map[d] for d in sorted_docs[:k]]

        # 8. Save merged search results to cache for 30 minutes (ttl=1800 seconds)
        set_cache(
            cache_key,
            final_results,
            ttl=1800
        )

        return final_results

    # Remove code chunks belonging to a deleted or modified file and refresh BM25 index
    def remove_file(self, file_path: str):
        self.vector.store.remove_by_metadata_path(file_path)
        if self.vector.store.texts:
            self.bm25.add_documents(self.vector.store.texts)
        else:
            self.bm25.bm25 = None
            self.bm25.documents = []