"""
Data extractor node — turns raw KB chunks + web results into a normalized
source registry and an `extracted_data` dict (indicators, baselines,
methods etc.) by running one structured Nova call per source in parallel.

Replaces the stub `extract_data_from_sources` in
backend/mel_agent_improvements.py with a real implementation.
"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.services.llm import call_nova_pro_structured
from app.services.mel_agent.prompts import (
    SYSTEM_PROMPT,
    build_extractor_prompt,
)
from app.services.mel_agent.schemas import EXTRACTOR_SCHEMA
from app.services.mel_agent.state import MelAgentState
from app.services.file_processing import build_document_proxy_url


_MAX_PARALLEL_EXTRACTORS = 5
# Cap how many sources we try to extract from, to keep latency + cost bounded.
_MAX_KB_SOURCES = 8
_MAX_WEB_SOURCES = 6


def data_extractor_node(state: MelAgentState) -> dict:
    kb_chunks = state.get("kb_chunks", []) or []
    web_results = state.get("web_results", []) or []
    program_info = state.get("program_info", {}) or {}

    events: list[dict] = []
    source_registry, sources_for_extract = _build_source_registry(kb_chunks, web_results)

    if not source_registry:
        events.append({
            "type": "status",
            "message": "No sources retrieved — writing from MEL best practices only.",
        })
        return {
            "source_registry": [],
            "extracted_data": _empty_extract(),
            "pending_events": events,
        }

    events.append({
        "type": "status",
        "message": (
            f"Extracting structured data from {len(sources_for_extract)} "
            f"source(s) ({sum(1 for s in source_registry if s['kind'] == 'kb')} KB, "
            f"{sum(1 for s in source_registry if s['kind'] == 'web')} web)..."
        ),
    })

    extracted = _empty_extract()

    def _extract_one(src: dict) -> dict | None:
        prompt = build_extractor_prompt(
            program_info=program_info,
            source_id=src["source_id"],
            title=src.get("title", ""),
            body=src.get("_body", ""),
        )
        try:
            return call_nova_pro_structured(
                prompt,
                json_schema=EXTRACTOR_SCHEMA,
                system_prompt=SYSTEM_PROMPT,
                max_tokens=900,
                temperature=0.2,
            )
        except Exception as e:
            sys.stderr.write(
                f"[mel.extractor] failed for {src['source_id']}: {e}\n"
            )
            sys.stderr.flush()
            return None

    if len(sources_for_extract) == 1:
        results = [_extract_one(sources_for_extract[0])]
    else:
        max_workers = min(_MAX_PARALLEL_EXTRACTORS, len(sources_for_extract))
        results = [None] * len(sources_for_extract)
        with ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="mel-extract",
        ) as ex:
            futures = {
                ex.submit(_extract_one, src): i
                for i, src in enumerate(sources_for_extract)
            }
            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    results[idx] = fut.result()
                except Exception as e:
                    sys.stderr.write(f"[mel.extractor] worker crash: {e}\n")
                    sys.stderr.flush()
                    results[idx] = None

    for src, payload in zip(sources_for_extract, results):
        if not isinstance(payload, dict):
            continue
        sid = src["source_id"]
        for indicator in (payload.get("indicators") or []):
            if not isinstance(indicator, dict):
                continue
            indicator["source_id"] = sid
            extracted["indicators"].append(indicator)
        for baseline in (payload.get("baselines") or []):
            if not isinstance(baseline, dict):
                continue
            baseline["source_id"] = sid
            extracted["baselines"].append(baseline)
        for method in (payload.get("data_collection_methods") or []):
            if not isinstance(method, dict):
                continue
            method["source_id"] = sid
            extracted["data_collection_methods"].append(method)
        for approach in (payload.get("evaluation_approaches") or []):
            if not isinstance(approach, dict):
                continue
            approach["source_id"] = sid
            extracted["evaluation_approaches"].append(approach)
        for figure in (payload.get("budget_figures") or []):
            if not isinstance(figure, dict):
                continue
            figure["source_id"] = sid
            extracted["budget_figures"].append(figure)

    summary_bits = []
    for kind in ("indicators", "baselines", "data_collection_methods",
                 "evaluation_approaches", "budget_figures"):
        n = len(extracted[kind])
        if n:
            summary_bits.append(f"{n} {kind.replace('_', ' ')}")
    summary = ", ".join(summary_bits) if summary_bits else "no structured data found"

    events.append({
        "type": "status",
        "message": f"Extracted {summary}.",
    })

    # Strip the heavy `_body` field before persisting.
    clean_registry: list[dict] = []
    for src in source_registry:
        s = dict(src)
        s.pop("_body", None)
        clean_registry.append(s)

    # Emit the source registry up-front so the frontend can resolve every
    # `kb-N` / `web-N` citation chip from the very first section_complete
    # event onward (otherwise the Sources drawer reads empty until the very
    # end of generation when finalize_node fires its own `sources` event).
    kb_sources = [s for s in clean_registry if s.get("kind") == "kb"]
    web_sources = [s for s in clean_registry if s.get("kind") == "web"]
    events.append({
        "type": "sources",
        "kb": kb_sources,
        "web": web_sources,
    })

    return {
        "source_registry": clean_registry,
        "extracted_data": extracted,
        "pending_events": events,
    }


# ---------------------------------------------------------------------------
# Source registry construction
# ---------------------------------------------------------------------------

def _build_source_registry(
    kb_chunks: list[dict],
    web_results: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Produce (full_registry, sources_with_extractable_text).

    `full_registry` includes every source (so the writer can cite them).
    `sources_with_extractable_text` is the bounded subset we actually run
    Nova extraction over — top-N KB by score, top-N web by recency.
    """
    registry: list[dict] = []

    # KB: dedupe by s3_key, keep best chunk per doc.
    seen_s3: dict[str, dict] = {}
    for chunk in kb_chunks:
        if not isinstance(chunk, dict):
            continue
        meta = chunk.get("metadata", {}) or {}
        s3_key = meta.get("s3_key", "") or ""
        if not s3_key:
            continue
        score = float(chunk.get("rrf_score", chunk.get("score", 0)) or 0)
        prev = seen_s3.get(s3_key)
        if prev is None or score > prev["_score"]:
            seen_s3[s3_key] = {
                "_score": score,
                "title": meta.get("title", "Untitled"),
                "s3_key": s3_key,
                "snippet": (meta.get("chunk_text") or meta.get("summary") or "")[:600],
                "_body": meta.get("chunk_text") or meta.get("summary") or "",
            }

    kb_sorted = sorted(seen_s3.values(), key=lambda x: x["_score"], reverse=True)
    for i, kb in enumerate(kb_sorted, 1):
        sid = f"kb-{i}"
        url = build_document_proxy_url(kb["s3_key"]) if kb.get("s3_key") else None
        registry.append({
            "source_id": sid,
            "kind": "kb",
            "title": kb["title"],
            "url": url,
            "s3_key": kb["s3_key"],
            "snippet": kb["snippet"],
            "_body": kb["_body"],
        })

    # Web: dedupe by URL; the upstream already deduped but be safe.
    seen_url: set[str] = set()
    web_sorted: list[dict] = []
    for r in web_results:
        if not isinstance(r, dict):
            continue
        url = (r.get("url") or "").strip()
        if not url or url in seen_url:
            continue
        seen_url.add(url)
        web_sorted.append(r)

    for i, w in enumerate(web_sorted, 1):
        sid = f"web-{i}"
        snippet = (w.get("snippet") or "").strip()
        registry.append({
            "source_id": sid,
            "kind": "web",
            "title": w.get("title") or w.get("url", ""),
            "url": w.get("url", ""),
            "snippet": snippet[:600],
            "source_engine": w.get("source_engine", ""),
            "published_date": w.get("published_date", ""),
            # snippet body is what we have for web, since we didn't
            # always run web_page_read.
            "_body": snippet,
        })

    # Pick a bounded subset to actually extract from — big enough for good
    # coverage, small enough to keep latency under 30s.
    kb_for_extract = [s for s in registry if s["kind"] == "kb"][:_MAX_KB_SOURCES]
    web_for_extract = [s for s in registry if s["kind"] == "web"][:_MAX_WEB_SOURCES]
    sources_for_extract = [
        s for s in (kb_for_extract + web_for_extract)
        if (s.get("_body") or "").strip()
    ]

    return registry, sources_for_extract


def _empty_extract() -> dict:
    return {
        "indicators": [],
        "baselines": [],
        "data_collection_methods": [],
        "evaluation_approaches": [],
        "budget_figures": [],
    }
