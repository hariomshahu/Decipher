"""
Shared retrieval helpers for Decipher tools.

Two pieces:

1. ``cached_hybrid_search``: a process-wide TTL cache around
   :func:`app.services.retrieval.hybrid_search`. Identical
   ``(query, filters)`` pairs issued by *different* tools within the
   same conversation share results. The cache lives in-process and
   times out after ``_CACHE_TTL_S`` so stale results never leak across
   long-lived tool sessions.

   The standing per-turn cache in ``tool_runner.py`` only covers the
   *outer* tool call shape (``knowledge_base_search``,
   ``intervention_finder``). It cannot collapse the THREE
   ``hybrid_search`` calls that ``intervention_finder`` makes
   internally, nor the two filtered/unfiltered passes inside
   ``knowledge_base_search``. This module fixes that — same KB
   embedding/BM25 round-trip used 5+ times per turn becomes a single
   round-trip + cache hits.

2. ``rerank_chunks_for_query``: thin wrapper around
   :func:`app.services.document_analysis.rerank_chunks_llm` that
   normalizes the Decipher chunk shape (``metadata.chunk_text`` etc.)
   so the reranker sees real passage text. Off by default; opt in via
   ``DECIPHER_KB_RERANK=1``. Each rerank costs ~1 extra Nova call per
   search and tends to concentrate the top-K on multiple chunks of a
   single high-scoring document, which trades source breadth for
   precision. Enable when precision on a narrow query matters more
   than breadth in the answer panel.

The hybrid cache is on by default (``DECIPHER_HYBRID_CACHE=0`` to
disable); the rerank is off by default. Both helpers are pure
pass-throughs when their flag is off, so call sites behave identically
to the legacy path under rollback.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time

from app.services.retrieval import hybrid_search as _raw_hybrid_search


# ---- cached_hybrid_search ---------------------------------------------------

_CACHE_TTL_S: float = 300.0
_CACHE_CAP: int = 64

_HYBRID_CACHE: dict[str, tuple[float, list[dict]]] = {}
_HYBRID_LOCK = threading.Lock()


def _hybrid_cache_key(query: str, filters: dict | None, top_k: int) -> str:
    """Stable key for the hybrid_search cache. Filters are JSON-canonicalized
    so dict ordering doesn't fork the cache."""
    payload = {
        "q": " ".join((query or "").split()).lower(),
        "f": filters or None,
        "k": int(top_k),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def _evict_expired_locked(now: float) -> None:
    expired = [k for k, (ts, _) in _HYBRID_CACHE.items() if (now - ts) > _CACHE_TTL_S]
    for k in expired:
        _HYBRID_CACHE.pop(k, None)
    if len(_HYBRID_CACHE) >= _CACHE_CAP:
        try:
            oldest = next(iter(_HYBRID_CACHE))
            _HYBRID_CACHE.pop(oldest, None)
        except StopIteration:
            pass


def _cache_enabled() -> bool:
    return os.environ.get("DECIPHER_HYBRID_CACHE", "1") != "0"


def cached_hybrid_search(
    query: str,
    filters: dict | None = None,
    top_k: int = 80,
) -> list[dict]:
    """Hybrid retrieval with a process-wide TTL cache.

    Returns the same shape as :func:`app.services.retrieval.hybrid_search`.
    Cache misses fall through to the raw function. Cache hits return the
    cached result list as-is (callers should not mutate it; they don't
    today).
    """
    if not _cache_enabled():
        return _raw_hybrid_search(query, filters=filters, top_k=top_k)

    key = _hybrid_cache_key(query, filters, top_k)
    now = time.time()

    with _HYBRID_LOCK:
        cached = _HYBRID_CACHE.get(key)
        if cached:
            ts, results = cached
            if (now - ts) <= _CACHE_TTL_S:
                sys.stderr.write(
                    f"[hybrid_cache] HIT q={query[:40]!r} "
                    f"top_k={top_k} ({len(results)} results)\n"
                )
                sys.stderr.flush()
                return results

    results = _raw_hybrid_search(query, filters=filters, top_k=top_k)

    with _HYBRID_LOCK:
        _evict_expired_locked(now)
        _HYBRID_CACHE[key] = (now, results)
    return results


def clear_hybrid_cache() -> None:
    """Drop all cached hybrid_search results. Test-only / safety hatch."""
    with _HYBRID_LOCK:
        _HYBRID_CACHE.clear()


# ---- rerank ----------------------------------------------------------------

def _rerank_enabled() -> bool:
    """Default OFF. Set ``DECIPHER_KB_RERANK=1`` (or ``true``/``on``/``yes``)
    to enable the LLM rerank pass.

    Kept off by default because the rerank tends to concentrate the
    top-K on multiple chunks of a single high-scoring document, which
    *reduces source breadth* in the final answer panel. Enable when
    precision matters more than breadth (e.g. narrow factual queries)."""
    return (os.environ.get("DECIPHER_KB_RERANK", "0") or "").strip().lower() in (
        "1", "true", "on", "yes",
    )


def _chunk_text(chunk: dict) -> str:
    """Pull the best available passage text out of a Pinecone-style chunk
    dict. Prefers full ``chunk_text``, falls back to ``summary`` or
    ``text``. Used to normalize chunks for the LLM reranker which
    expects a single ``text`` key."""
    meta = chunk.get("metadata") or {}
    return (
        chunk.get("chunk_text")
        or chunk.get("text")
        or meta.get("chunk_text")
        or meta.get("summary")
        or meta.get("text")
        or ""
    )


def rerank_chunks_for_query(
    query: str,
    chunks: list[dict],
    top_k: int = 15,
) -> list[dict]:
    """Optional cross-encoder-style rerank over the chunks. Off by
    default; set ``DECIPHER_KB_RERANK=1`` to enable.

    Implementation reuses
    :func:`app.services.document_analysis.rerank_chunks_llm`, which
    issues a single Nova call asking for relevance scores 0-10 and
    sorts the chunks by score. We add a normalization step that
    flattens ``metadata.chunk_text`` into the ``text`` key the rerank
    function expects, runs it, then re-reads the original chunks in
    the new order.

    If the underlying reranker fails, we silently return the original
    chunks (sorted as the caller produced them). The reranker is a
    quality boost, not a correctness requirement.
    """
    if not _rerank_enabled() or not chunks or len(chunks) <= 3:
        return chunks[:top_k]

    try:
        from app.services.document_analysis import rerank_chunks_llm
    except ImportError as e:
        sys.stderr.write(f"[rerank] import failed; passthrough: {e}\n")
        sys.stderr.flush()
        return chunks[:top_k]

    flat: list[dict] = []
    for c in chunks[:30]:
        text = _chunk_text(c)
        if not text:
            continue
        flat.append({
            "_orig": c,
            "text": text,
        })
    if len(flat) <= 3:
        return chunks[:top_k]

    try:
        ranked = rerank_chunks_llm(query, flat, top_k=top_k)
    except Exception as e:
        sys.stderr.write(f"[rerank] failed; passthrough: {e}\n")
        sys.stderr.flush()
        return chunks[:top_k]

    ordered: list[dict] = []
    seen: set[int] = set()
    for r in ranked:
        orig = r.get("_orig")
        if not isinstance(orig, dict):
            continue
        oid = id(orig)
        if oid in seen:
            continue
        seen.add(oid)
        score = r.get("relevance_score")
        if isinstance(score, (int, float)):
            orig["rerank_score"] = float(score)
        ordered.append(orig)

    if len(ordered) < top_k:
        for c in chunks:
            if id(c) in seen:
                continue
            ordered.append(c)
            seen.add(id(c))
            if len(ordered) >= top_k:
                break

    sys.stderr.write(
        f"[rerank] reranked {len(flat)} chunks -> top {min(top_k, len(ordered))}\n"
    )
    sys.stderr.flush()
    return ordered[:top_k]
