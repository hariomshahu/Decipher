"""
Decfinder router: /api/decfinder/* endpoints.

Thin FastAPI wrapper around the existing logic in `decfinder_api.py`
(originally written for Flask) so the same document-discovery feature
is reachable from the FastAPI server that the dev / prod stack runs.

Only the endpoints actually consumed by the frontend-v2 Decfinder page
are exposed: `list` and `search`. Filter options are intentionally
omitted (the v2 UI does not surface manual filters yet).
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import sys
from html import escape
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.dependencies.clients import get_s3

# Ensure top-level backend modules are importable when this router is
# loaded via `app.routers.decfinder` (mirrors what dependencies/clients.py
# does for `retrieval_system` / `filter_extractor`).
sys.path.insert(0, "/home/ec2-user/backend")

# Reuse helpers + the Pinecone / HybridRetriever singletons created at
# import time inside `decfinder_api`. This avoids a second Pinecone client
# and keeps cleanup behavior consistent with the legacy Flask handler.
from decfinder_api import (  # noqa: E402  (import after sys.path mutation)
    clean_document_metadata,
    hybrid_retriever,
    filter_extractor,
    metadata_index,
)

S3_BUCKET = os.getenv("S3_BUCKET")

router = APIRouter(prefix="/api/decfinder", tags=["decfinder"])

# Estimated total document count — large enough to drive the v2 paginator
# without forcing an O(N) S3 scan on every list request.
ESTIMATED_TOTAL = 90000


def _generate_presigned_url(s3_key: str, expiration: int = 3600) -> str | None:
    s3 = get_s3()
    try:
        return s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": S3_BUCKET, "Key": s3_key},
            ExpiresIn=expiration,
        )
    except Exception as e:
        print(f"Error generating presigned URL: {e}")
        return None


def _doc_payload(
    metadata: dict,
    *,
    doc_id: Any,
    score: float = 1.0,
    snippet: str | None = None,
) -> dict:
    cleaned = clean_document_metadata(dict(metadata))
    s3_key = cleaned.get("s3_key")
    return {
        "id": doc_id or s3_key,
        "title": cleaned.get("title", "Unknown"),
        "region": cleaned.get("region"),
        "countries": cleaned.get("countries", cleaned.get("country", [])),
        "sectors": cleaned.get("sectors", []),
        "fiscal_year": cleaned.get("fiscal_year", []),
        "document_date": cleaned.get("document_date"),
        "summary": cleaned.get("summary", "") or "",
        "snippet": snippet,
        "s3_key": s3_key,
        "url": _generate_presigned_url(s3_key) if s3_key else None,
        "score": score,
    }


# ─── Hybrid retrieval, snippets, and sort ────────────────────────────────

# RRF weights — metadata is doc-level so it stays the strongest signal,
# dense recovers semantically-similar body text, sparse helps exact phrases.
_RRF_K = 60
_WEIGHTS = {"metadata": 2.0, "dense": 1.5, "sparse": 1.0}
_TOKEN_RE = re.compile(r"[A-Za-z0-9]{3,}")
_DATE_PREFIX_RE = re.compile(r"^\d{4}")


def _doc_level_rrf(query: str, filters: dict, top_k: int = 200) -> list[dict]:
    """Document-level reciprocal rank fusion across metadata + dense + sparse.

    Returns a list of {"score", "hit", "chunk", "chunk_score"} sorted by
    fused score. `hit` is the underlying Pinecone match dict whose
    `metadata` should be used to build the response payload.
    """
    if not query:
        return []
    if not hybrid_retriever.get_embedding(query):
        # Embedding failure surfaces as zero results (rather than 500); the
        # fallback chain in /search will still try alternative passes.
        return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        f_meta = ex.submit(hybrid_retriever.search_metadata_index, query, filters, top_k)
        f_dense = ex.submit(hybrid_retriever.search_dense_index, query, filters, top_k)
        f_sparse = ex.submit(hybrid_retriever.search_sparse_index, query, filters, top_k)
        meta_hits = f_meta.result() or []
        dense_hits = f_dense.result() or []
        sparse_hits = f_sparse.result() or []

    def _rollup(hits: list) -> list:
        # Reduce chunk-level hits to one entry per s3_key — keep the
        # highest-scoring chunk so the doc's RRF rank reflects best chunk.
        best_per_doc: dict[str, dict] = {}
        for h in hits:
            md = h.get("metadata", {}) or {}
            s3 = md.get("s3_key")
            if not s3:
                continue
            prev = best_per_doc.get(s3)
            if prev is None or h.get("score", 0) > prev.get("score", 0):
                best_per_doc[s3] = h
        return sorted(best_per_doc.values(), key=lambda h: h.get("score", 0), reverse=True)

    lists = {
        "metadata": _rollup(meta_hits),
        "dense": _rollup(dense_hits),
        "sparse": _rollup(sparse_hits),
    }

    fused: dict[str, dict] = {}
    for source, ranked in lists.items():
        w = _WEIGHTS[source]
        for rank, h in enumerate(ranked, start=1):
            md = h.get("metadata", {}) or {}
            s3 = md.get("s3_key")
            if not s3:
                continue
            entry = fused.setdefault(
                s3, {"score": 0.0, "hit": h, "chunk": None, "chunk_score": -1.0}
            )
            entry["score"] += w / (_RRF_K + rank)
            # Prefer the metadata-index hit's metadata (richer: title,
            # summary, region, sectors) but remember the strongest chunk
            # text across dense/sparse for snippet generation.
            if source == "metadata":
                entry["hit"] = h
            chunk_text = md.get("chunk_text")
            if chunk_text and h.get("score", 0) > entry["chunk_score"]:
                entry["chunk"] = chunk_text
                entry["chunk_score"] = h.get("score", 0)

    return sorted(fused.values(), key=lambda e: e["score"], reverse=True)[:top_k]


def _make_snippet(chunk_text: str | None, query: str, max_len: int = 280) -> str | None:
    """Produce an HTML-safe snippet with <mark> highlights around query terms."""
    if not chunk_text:
        return None
    terms = {t.lower() for t in _TOKEN_RE.findall(query or "")}
    text = chunk_text.strip()
    lower = text.lower()
    pos = -1
    for t in terms:
        i = lower.find(t)
        if i >= 0 and (pos < 0 or i < pos):
            pos = i
    if pos > 60:
        text = "..." + text[pos - 60 :]
    if len(text) > max_len:
        text = text[: max_len - 3].rsplit(" ", 1)[0] + "..."
    safe = escape(text)
    if terms:
        pattern = re.compile(
            r"(" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)) + r")",
            re.IGNORECASE,
        )
        safe = pattern.sub(r"<mark>\1</mark>", safe)
    return safe


def _sort_documents(docs: list[dict], sort: str) -> list[dict]:
    """Sort a doc list by the user's choice; relevance preserves input order."""
    if sort == "title":
        return sorted(docs, key=lambda d: (d.get("title") or "").lower())
    if sort in ("date_desc", "date_asc"):
        def _key(d: dict) -> str:
            v = (d.get("document_date") or "").strip()
            return v if _DATE_PREFIX_RE.match(v) else ""

        return sorted(docs, key=_key, reverse=(sort == "date_desc"))
    return docs


def _list_from_s3(page: int, per_page: int, sort: str = "relevance") -> dict:
    """Mirror of decfinder_api._list_from_s3 (no filters path)."""
    s3 = get_s3()
    s3_metadata_prefix = os.getenv("S3_METADATA_PREFIX", "metadata/")

    skip_count = (page - 1) * per_page
    fetch_count = per_page + 10

    metadata_file_keys: list[str] = []
    files_skipped = 0
    continuation_token: str | None = None

    while len(metadata_file_keys) < fetch_count:
        list_kwargs: dict[str, Any] = {
            "Bucket": S3_BUCKET,
            "Prefix": s3_metadata_prefix,
            "MaxKeys": (
                min(1000, skip_count - files_skipped + fetch_count)
                if files_skipped < skip_count
                else fetch_count
            ),
        }
        if continuation_token:
            list_kwargs["ContinuationToken"] = continuation_token

        response = s3.list_objects_v2(**list_kwargs)
        if "Contents" not in response:
            break

        for obj in response["Contents"]:
            if not obj["Key"].endswith(".metadata.json"):
                continue
            if files_skipped < skip_count:
                files_skipped += 1
                continue
            metadata_file_keys.append(obj["Key"])
            if len(metadata_file_keys) >= fetch_count:
                break

        if not response.get("IsTruncated", False):
            break
        continuation_token = response.get("NextContinuationToken")

    if not metadata_file_keys:
        return {
            "success": True,
            "documents": [],
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": ESTIMATED_TOTAL,
                "total_pages": ESTIMATED_TOTAL // per_page,
            },
        }

    def _fetch(file_key: str) -> dict | None:
        try:
            obj = s3.get_object(Bucket=S3_BUCKET, Key=file_key)
            return json.loads(obj["Body"].read().decode("utf-8"))
        except Exception as e:
            print(f"Error fetching {file_key}: {e}")
            return None

    documents: list[dict] = []
    seen_s3_keys: set[str] = set()

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        future_to_key = {executor.submit(_fetch, key): key for key in metadata_file_keys}
        for future in concurrent.futures.as_completed(future_to_key):
            if len(documents) >= per_page:
                break
            metadata = future.result()
            if not metadata:
                continue
            s3_key = metadata.get("s3_key")
            if not s3_key or s3_key in seen_s3_keys:
                continue
            seen_s3_keys.add(s3_key)
            documents.append(_doc_payload(metadata, doc_id=s3_key))

    # In list-mode (no query) "relevance" has no meaning; default to title
    # so the page shown is at least stable and human-friendly.
    documents = _sort_documents(documents, sort if sort != "relevance" else "title")
    documents = documents[:per_page]
    has_more = len(metadata_file_keys) > per_page

    return {
        "success": True,
        "documents": documents,
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": ESTIMATED_TOTAL,
            "total_pages": ESTIMATED_TOTAL // per_page,
            "has_more": has_more,
        },
    }


def _list_from_pinecone(page: int, per_page: int, filters: dict, sort: str = "relevance") -> dict:
    """Mirror of decfinder_api._list_from_pinecone (filters path)."""
    query_embedding = hybrid_retriever.get_embedding("document report")
    if not query_embedding:
        raise HTTPException(status_code=500, detail="Failed to generate query embedding")

    pinecone_filter = hybrid_retriever.build_filter(filters) if filters else {}
    results = metadata_index.query(
        vector=query_embedding,
        top_k=200,
        include_metadata=True,
        filter=pinecone_filter or None,
    )
    matches = results.get("matches", [])

    documents: list[dict] = []
    seen_s3_keys: set[str] = set()
    for match in matches:
        if isinstance(match, dict):
            metadata = match.get("metadata", {}) or {}
            match_id = match.get("id")
        else:
            metadata = getattr(match, "metadata", {}) or {}
            match_id = getattr(match, "id", None)

        s3_key = metadata.get("s3_key")
        if not s3_key or s3_key in seen_s3_keys:
            continue
        seen_s3_keys.add(s3_key)
        documents.append(_doc_payload(metadata, doc_id=match_id))

    # No query in list-mode → "relevance" is meaningless; fall back to title.
    documents = _sort_documents(documents, sort if sort != "relevance" else "title")
    total = len(documents)

    start = (page - 1) * per_page
    end = start + per_page
    paginated = documents[start:end]

    return {
        "success": True,
        "documents": paginated,
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if total > 0 else 0,
        },
    }


_VALID_SORTS = {"relevance", "date_desc", "date_asc", "title"}


def _normalize_sort(sort: str | None) -> str:
    return sort if sort in _VALID_SORTS else "relevance"


@router.get("/list")
async def list_documents(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    sort: str = Query("relevance"),
    region: list[str] = Query(default_factory=list),
    country: list[str] = Query(default_factory=list),
    sector: list[str] = Query(default_factory=list),
    fiscal_year: list[str] = Query(default_factory=list),
):
    sort = _normalize_sort(sort)
    filters: dict[str, list[str]] = {}
    if region:
        filters["region"] = region
    if country:
        filters["country"] = country
    if sector:
        filters["sectors"] = sector
    if fiscal_year:
        filters["fiscal_year"] = fiscal_year

    try:
        if filters:
            return _list_from_pinecone(page, per_page, filters, sort)
        return _list_from_s3(page, per_page, sort)
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"success": False, "error": str(e)}


class SearchRequest(BaseModel):
    query: str = ""
    filters: dict[str, Any] = Field(default_factory=dict)
    page: int = 1
    per_page: int = 20
    sort: str = "relevance"


def _run_metadata_search(query: str, filters: dict) -> list:
    """One Pinecone metadata search, with or without query."""
    if query:
        results = hybrid_retriever.search_metadata_index(
            query=query, filters=filters, top_k=200
        )
        return results if isinstance(results, list) else []

    query_embedding = hybrid_retriever.get_embedding("document report")
    if not query_embedding:
        raise HTTPException(status_code=500, detail="Failed to generate query embedding")
    pinecone_filter = hybrid_retriever.build_filter(filters) if filters else {}
    results = metadata_index.query(
        vector=query_embedding,
        top_k=200,
        include_metadata=True,
        filter=pinecone_filter or None,
    )
    return results.get("matches", [])


# Order in which AI-extracted filters are dropped when the strict combo
# returns zero matches. Region is dropped first because the underlying
# taxonomy frequently mis-tags region (e.g. India docs labeled with the
# wrong region), so it's the noisiest filter. Country is held until last
# since it is usually the most user-intent-bearing field.
_RELAX_ORDER = ["region", "fiscal_year", "sectors", "country"]


def _entries_from_metadata_only(query: str, filters: dict) -> list[dict]:
    """Compatibility shim: when there's no query, fall back to a vector-only
    metadata-index search and adapt to the {score, hit, chunk} shape."""
    raw = _run_metadata_search(query, filters)
    out: list[dict] = []
    for h in raw:
        score = h.get("score", 0) if isinstance(h, dict) else getattr(h, "score", 0)
        if not isinstance(h, dict):
            h = {
                "id": getattr(h, "id", None),
                "score": score,
                "metadata": getattr(h, "metadata", {}) or {},
            }
        out.append({"score": score, "hit": h, "chunk": None, "chunk_score": -1.0})
    return out


def _hybrid_search(query: str, filters: dict, top_k: int = 200) -> list[dict]:
    """Always returns entries in the {score, hit, chunk, chunk_score} shape."""
    if query:
        return _doc_level_rrf(query, filters, top_k)
    return _entries_from_metadata_only(query, filters)


@router.post("/search")
async def search_documents(payload: SearchRequest):
    try:
        manual_filters = payload.filters or {}
        filters: dict[str, list[str]] = {}
        sort = _normalize_sort(payload.sort)

        def _coerce(v: Any) -> list[str]:
            if v is None or v == "":
                return []
            return v if isinstance(v, list) else [v]

        # Manual filters from the UI are sticky — never relaxed.
        manual_keys: set[str] = set()
        if manual_filters.get("region"):
            filters["region"] = _coerce(manual_filters["region"])
            manual_keys.add("region")
        if manual_filters.get("country"):
            filters["country"] = _coerce(manual_filters["country"])
            manual_keys.add("country")
        if manual_filters.get("sectors"):
            filters["sectors"] = _coerce(manual_filters["sectors"])
            manual_keys.add("sectors")
        if manual_filters.get("fiscal_year"):
            filters["fiscal_year"] = _coerce(manual_filters["fiscal_year"])
            manual_keys.add("fiscal_year")

        query = (payload.query or "").strip()
        if query:
            ai_filters = filter_extractor.extract_filters_from_query(query) or {}
            for key, value in ai_filters.items():
                if key not in filters or not filters[key]:
                    filters[key] = value
                elif isinstance(filters[key], list) and isinstance(value, list):
                    filters[key] = list(set(filters[key] + value))

        extracted_filters = dict(filters) if query else {}
        applied_filters = dict(filters)
        dropped_filters: list[str] = []

        # Filtered hybrid pass (metadata + dense + sparse fused per s3_key).
        entries = _hybrid_search(query, applied_filters)

        # Progressive fallback: when the AI extracted a filter combination
        # that the (sometimes mis-tagged) indexes can't satisfy, relax
        # AI-only filters one at a time until we get matches. Manual UI
        # filters are preserved.
        if query and not entries and applied_filters:
            for key in _RELAX_ORDER:
                if key in manual_keys:
                    continue
                if key in applied_filters:
                    applied_filters.pop(key)
                    dropped_filters.append(key)
                    entries = _hybrid_search(query, applied_filters)
                    if entries:
                        break

            # Last-ditch fallback: vector relevance only (no AI filters).
            if not entries and applied_filters and not manual_keys:
                applied_filters = {}
                entries = _hybrid_search(query, applied_filters)

        # Always also run an unfiltered hybrid pass so the user sees both
        # filter-targeted hits AND broader semantic matches that may be
        # relevant but mis-tagged. Manual UI filters still constrain it.
        if query:
            base_filters = {k: v for k, v in dict(filters).items() if k in manual_keys}
            unfiltered_entries = _hybrid_search(query, base_filters)
        else:
            unfiltered_entries = []

        documents: list[dict] = []
        seen_s3_keys: set[str] = set()
        for entry in list(entries) + list(unfiltered_entries):
            hit = entry.get("hit") or {}
            metadata = hit.get("metadata", {}) or {}
            s3_key = metadata.get("s3_key")
            if not s3_key or s3_key in seen_s3_keys:
                continue
            seen_s3_keys.add(s3_key)
            snippet = _make_snippet(entry.get("chunk"), query) if query else None
            documents.append(
                _doc_payload(
                    metadata,
                    doc_id=hit.get("id"),
                    score=entry.get("score", 0),
                    snippet=snippet,
                )
            )

        documents = _sort_documents(documents, sort)
        total = len(documents)
        start = (payload.page - 1) * payload.per_page
        end = start + payload.per_page
        paginated = documents[start:end]

        return {
            "success": True,
            "documents": paginated,
            "extracted_filters": extracted_filters,
            "applied_filters": applied_filters if query else {},
            "dropped_filters": dropped_filters,
            "pagination": {
                "page": payload.page,
                "per_page": payload.per_page,
                "total": total,
                "total_pages": (total + payload.per_page - 1) // payload.per_page,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"success": False, "error": str(e)}
