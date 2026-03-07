"""
Thin wrapper around the existing retrieval_system and filter_extractor modules.
"""

from __future__ import annotations

from app.dependencies.clients import get_retrieval_system, get_filter_extractor


def extract_filters(query: str) -> dict | None:
    fe = get_filter_extractor()
    if fe is None:
        return None
    return fe.extract_filters_from_query(query)


def hybrid_search(query: str, filters: dict | None = None, top_k: int = 150) -> list[dict]:
    rs = get_retrieval_system()
    if rs is None:
        return []
    results = rs.method5_hybrid_current(query=query, filters=filters, top_k=top_k)
    return results.get("results", [])


def format_filters_info(filters: dict | None) -> str | None:
    if not filters:
        return None
    parts: list[str] = []
    for key, value in filters.items():
        if isinstance(value, list):
            parts.append(f"{key}: {', '.join(map(str, value))}")
        else:
            parts.append(f"{key}: {value}")
    return "; ".join(parts)
