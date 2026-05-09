"""
Knowledge base search tool -- hybrid search over the USAID document corpus.

FIXES the chunk identification bug where text[:100] was used as dedup key,
causing collisions when different chunks share the same opening text.
Now uses stable Pinecone vector IDs for deduplication.
"""

from __future__ import annotations

import json

from app.services.decipher_agent.retrieval_utils import (
    cached_hybrid_search,
    rerank_chunks_for_query,
)
from app.services.retrieval import extract_filters


def _stable_chunk_id(chunk: dict) -> str:
    """Build a stable dedup key from Pinecone metadata rather than text prefix."""
    vid = chunk.get("id", "")
    if vid:
        return vid
    meta = chunk.get("metadata", {})
    s3_key = meta.get("s3_key", "")
    chunk_id = meta.get("chunk_id", "")
    if s3_key and chunk_id != "":
        return f"{s3_key}:{chunk_id}"
    return meta.get("chunk_text", "")[:200]


def _dedup_results(results: list[dict]) -> list[dict]:
    """Deduplicate results using stable chunk IDs."""
    seen: set[str] = set()
    deduped: list[dict] = []
    for chunk in results:
        cid = _stable_chunk_id(chunk)
        if cid not in seen:
            seen.add(cid)
            deduped.append(chunk)
    return deduped


def _format_chunks(chunks: list[dict], max_results: int = 15) -> list[dict]:
    """Format raw chunks into structured result dicts."""
    formatted: list[dict] = []
    for i, chunk in enumerate(chunks[:max_results]):
        meta = chunk.get("metadata", {})
        text = meta.get("chunk_text", "") or meta.get("summary", "") or meta.get("text", "")
        sectors = meta.get("sectors", [])
        if isinstance(sectors, list):
            sectors = ", ".join(s for s in sectors if s != "unknown")
        formatted.append({
            "rank": i + 1,
            "doc_title": meta.get("title", "Unknown"),
            "s3_key": meta.get("s3_key", ""),
            "score": round(chunk.get("rrf_score", chunk.get("score", 0)), 4),
            "text_preview": text[:600] if text else "",
            "chunk_id": meta.get("chunk_id", ""),
            "region": meta.get("region", ""),
            "sectors": sectors,
            "country": meta.get("country", []),
        })
    return formatted


def _format_full_chunks(chunks: list[dict]) -> list[dict]:
    """Format ALL chunks for state persistence (not sent to the agent LLM).

    Keeps full chunk_text (not truncated) so the synthesis map stage can
    produce meaningful per-document summaries.
    """
    formatted: list[dict] = []
    for i, chunk in enumerate(chunks):
        meta = chunk.get("metadata", {})
        text = meta.get("chunk_text", "") or meta.get("summary", "") or meta.get("text", "")
        formatted.append({
            "rank": i + 1,
            "doc_title": meta.get("title", "Unknown"),
            "s3_key": meta.get("s3_key", ""),
            "score": round(chunk.get("rrf_score", chunk.get("score", 0)), 4),
            "chunk_text": text,
            "chunk_id": meta.get("chunk_id", ""),
            "region": meta.get("region", ""),
            "country": meta.get("country", []),
        })
    return formatted


def knowledge_base_search(tool_input: dict) -> str:
    """Search the USAID knowledge base with hybrid retrieval.

    Strategy: search WITH filters first, then ALSO search WITHOUT filters.
    Merge both result sets so we never miss relevant documents due to
    filter mismatches (e.g. 'sub-Saharan Africa' vs 'Sub-Saharan Africa').
    """
    query = tool_input.get("query", "")
    if not query:
        return json.dumps({"error": "query is required"})

    raw_filters = tool_input.get("filters")
    filters = None
    if raw_filters and isinstance(raw_filters, dict):
        filters = raw_filters
    elif not raw_filters:
        filters = extract_filters(query)

    filtered_results = []
    if filters:
        filtered_results = cached_hybrid_search(query, filters=filters, top_k=80)

    unfiltered_results = cached_hybrid_search(query, filters=None, top_k=80)

    filtered_deduped = _dedup_results(filtered_results)
    unfiltered_deduped = _dedup_results(unfiltered_results)

    seen_ids: set[str] = set()
    merged: list[dict] = []

    for chunk in filtered_deduped:
        cid = _stable_chunk_id(chunk)
        if cid not in seen_ids:
            seen_ids.add(cid)
            merged.append(chunk)

    for chunk in unfiltered_deduped:
        cid = _stable_chunk_id(chunk)
        if cid not in seen_ids:
            seen_ids.add(cid)
            merged.append(chunk)

    # Cross-encoder/LLM rerank pass. Off by default; flip on via
    # DECIPHER_KB_RERANK=1. The reranker re-orders the merged list so
    # the top 15 we surface to the LLM is the highest-precision subset
    # of the 80+80 raw retrievals — but it tends to concentrate the
    # top-K on multiple chunks of the same high-scoring document,
    # which reduces source-panel breadth, so we ship it opt-in. Falls
    # through gracefully on any error.
    merged = rerank_chunks_for_query(query, merged, top_k=max(30, 15))

    formatted = _format_chunks(merged, max_results=15)
    full_chunks = _format_full_chunks(merged)

    return json.dumps({
        "total_results": len(merged),
        "showing": len(formatted),
        "filters_used": filters,
        "filtered_count": len(filtered_deduped),
        "unfiltered_count": len(unfiltered_deduped),
        "results": formatted,
        "full_chunks": full_chunks,
    })
