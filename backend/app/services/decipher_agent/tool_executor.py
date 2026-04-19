"""
Tool executor node -- dispatches tool calls from the agent node
to the actual tool implementations and captures results.

After a knowledge_base_search, automatically triggers a batch deep-read
of the top unique documents for richer evidence synthesis.
"""

from __future__ import annotations

import json
import sys
import time
import uuid

from app.services.decipher_agent.state import DecipherAgentState, ToolCallRecord
from app.services.decipher_agent.tools import TOOL_REGISTRY
from app.services.decipher_agent.tools.batch_deep_read import batch_deep_read
from app.services.file_processing import build_document_proxy_url


def tool_executor_node(state: DecipherAgentState) -> dict:
    """Execute tool calls from the latest agent message."""
    messages = state.get("messages", [])
    uploaded_files = state.get("uploaded_files", [])
    query = state.get("query", "")

    last_msg = messages[-1] if messages else {}
    tool_calls = []
    if isinstance(last_msg, dict) and last_msg.get("role") == "agent_action":
        tool_calls = last_msg.get("tool_calls", [])

    if not tool_calls:
        return {}

    new_messages: list[dict] = []
    new_tool_log: list[ToolCallRecord] = []
    events: list[dict] = []

    accumulated_sources: list[dict] = list(state.get("sources", []))
    accumulated_chunks: list[dict] = list(state.get("retrieved_chunks", []))
    accumulated_web: list[dict] = list(state.get("web_results", []))
    accumulated_deep: dict = dict(state.get("deep_read_texts", {}) or {})
    accumulated_webpage: dict = dict(state.get("web_page_texts", {}) or {})

    kb_search_s3_keys: list[str] = []
    web_search_urls: list[tuple[str, str]] = []

    for tc in tool_calls:
        call_id = tc.get("id", "?")
        tool_name = tc.get("tool_name", "")
        tool_input = tc.get("tool_input", {})

        tool_fn = TOOL_REGISTRY.get(tool_name)
        if not tool_fn:
            output = json.dumps({"error": f"Unknown tool: {tool_name}"})
            summary = f"Error: unknown tool '{tool_name}'"
        else:
            if tool_name == "upload_analyzer" and uploaded_files:
                if "user_id" not in tool_input:
                    for uf in uploaded_files:
                        uid = uf.get("user_id", "")
                        if uid:
                            tool_input["user_id"] = uid
                            break

            start_ms = time.time()
            try:
                output = tool_fn(tool_input)
            except Exception as e:
                sys.stderr.write(f"Tool {tool_name} error: {e}\n")
                output = json.dumps({"error": str(e)})
            duration_ms = int((time.time() - start_ms) * 1000)

            summary = _summarize_output(tool_name, output)

            try:
                parsed_output = json.loads(output)
                _accumulate_context(
                    tool_name, parsed_output,
                    accumulated_chunks, accumulated_sources, accumulated_web,
                    accumulated_deep, accumulated_webpage,
                )
                if tool_name == "knowledge_base_search":
                    full_chunks = parsed_output.get("full_chunks") or parsed_output.get("results", [])
                    for r in full_chunks:
                        sk = r.get("s3_key", "")
                        if sk and sk not in kb_search_s3_keys:
                            kb_search_s3_keys.append(sk)
                elif tool_name == "web_search":
                    full_results = parsed_output.get("full_results") or parsed_output.get("results", [])
                    for r in full_results:
                        u = r.get("url", "")
                        t = r.get("title", "")
                        if u and all(u != x[0] for x in web_search_urls):
                            web_search_urls.append((u, t))
            except (json.JSONDecodeError, Exception):
                pass

        new_messages.append({
            "role": "tool_result",
            "tool_name": tool_name,
            "tool_input": tool_input,
            "tool_output": output,
            "id": call_id,
        })

        record: ToolCallRecord = {
            "id": call_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "tool_output": output,
            "summary": summary,
            "duration_ms": duration_ms if 'duration_ms' in dir() else 0,
        }
        new_tool_log.append(record)

        events.append({
            "type": "tool_result",
            "tool": tool_name,
            "id": call_id,
            "summary": summary,
            "details": _safe_details(tool_name, output),
        })

    if kb_search_s3_keys:
        _auto_deep_read(
            kb_search_s3_keys, query,
            new_messages, new_tool_log, events,
            accumulated_sources, accumulated_deep,
        )

    if web_search_urls:
        _auto_web_page_read(
            web_search_urls, query,
            new_messages, new_tool_log, events,
            accumulated_sources, accumulated_webpage,
        )

    result: dict = {
        "messages": new_messages,
        "tool_calls_log": new_tool_log,
        "pending_events": events,
    }

    if accumulated_chunks:
        result["retrieved_chunks"] = accumulated_chunks
    if accumulated_sources:
        result["sources"] = accumulated_sources
    if accumulated_web:
        result["web_results"] = accumulated_web
    if accumulated_deep:
        result["deep_read_texts"] = accumulated_deep
    if accumulated_webpage:
        result["web_page_texts"] = accumulated_webpage

    return result


def _auto_deep_read(
    s3_keys: list[str],
    focus: str,
    messages: list[dict],
    tool_log: list[ToolCallRecord],
    events: list[dict],
    sources: list[dict],
    deep_read_texts: dict,
) -> None:
    """Automatically batch deep-read top KB documents after a search."""
    call_id = f"auto-{uuid.uuid4().hex[:6]}"

    top_keys = s3_keys[:8]

    events.append({
        "type": "tool_call",
        "tool": "batch_document_analysis",
        "input": {
            "documents": len(top_keys),
            "focus": focus,
        },
        "id": call_id,
    })

    start_ms = time.time()
    try:
        output = batch_deep_read(top_keys, focus)
    except Exception as e:
        sys.stderr.write(f"[auto_deep_read] error: {e}\n")
        output = json.dumps({"error": str(e)})
    duration_ms = int((time.time() - start_ms) * 1000)

    summary = _summarize_batch_output(output)

    messages.append({
        "role": "tool_result",
        "tool_name": "batch_document_analysis",
        "tool_input": {"s3_keys": top_keys, "focus": focus},
        "tool_output": output,
        "id": call_id,
    })

    tool_log.append({
        "id": call_id,
        "tool_name": "batch_document_analysis",
        "tool_input": {"documents": len(top_keys), "focus": focus},
        "tool_output": output,
        "summary": summary,
        "duration_ms": duration_ms,
    })

    try:
        parsed = json.loads(output)
        analysis_text = parsed.get("analysis", "")
        for sk in parsed.get("s3_keys_analyzed", []):
            existing_keys = {s.get("s3_key") for s in sources}
            if sk not in existing_keys:
                sources.append({
                    "id": str(len(sources) + 1),
                    "title": sk.split("/")[-1].replace(".txt", ""),
                    "s3_key": sk,
                })
            if analysis_text and sk not in deep_read_texts:
                deep_read_texts[sk] = analysis_text
    except (json.JSONDecodeError, Exception):
        pass

    events.append({
        "type": "tool_result",
        "tool": "batch_document_analysis",
        "id": call_id,
        "summary": summary,
        "details": _safe_details("batch_document_analysis", output),
    })


_AUTHORITATIVE_DOMAINS = (
    "who.int", "worldbank.org", "brookings.edu", "un.org", "unicef.org",
    "unesco.org", "undp.org", "usaid.gov", "pmc.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov", "nih.gov", "nature.com", "sciencedirect.com",
    "thelancet.com", "bmj.com", "reuters.com", "bbc.com", "bbc.co.uk",
    "oecd.org", "imf.org", "wfp.org", "unhcr.org", "cdc.gov",
    "frontiersin.org", "wiley.com", "springer.com", "sagepub.com",
    "plos.org", "jstor.org", "tandfonline.com", "cambridge.org",
    "oxfordjournals.org", "ifpri.org", "odi.org",
)


def _is_authoritative(url: str) -> bool:
    url_lower = url.lower()
    return any(dom in url_lower for dom in _AUTHORITATIVE_DOMAINS)


def _auto_web_page_read(
    urls_with_titles: list[tuple[str, str]],
    focus: str,
    messages: list[dict],
    tool_log: list[ToolCallRecord],
    events: list[dict],
    sources: list[dict],
    web_page_texts: dict,
) -> None:
    """Automatically read the top 2-3 authoritative web pages after a web_search."""
    from app.services.decipher_agent.tools.web_page_read import web_page_read

    authoritative = [(u, t) for u, t in urls_with_titles if _is_authoritative(u)]
    targets = authoritative[:3]
    if len(targets) < 2:
        for u, t in urls_with_titles:
            if (u, t) not in targets and not any(u == x[0] for x in targets):
                targets.append((u, t))
            if len(targets) >= 3:
                break

    targets = [(u, t) for u, t in targets if u not in web_page_texts][:3]

    if not targets:
        return

    for url, title in targets:
        call_id = f"auto-{uuid.uuid4().hex[:6]}"

        events.append({
            "type": "tool_call",
            "tool": "web_page_read",
            "input": {"url": url, "focus": focus},
            "id": call_id,
        })

        start_ms = time.time()
        try:
            output = web_page_read({"url": url, "focus": focus})
        except Exception as e:
            sys.stderr.write(f"[auto_web_page_read] error for {url}: {e}\n")
            output = json.dumps({"error": str(e), "url": url})
        duration_ms = int((time.time() - start_ms) * 1000)

        summary = _summarize_output("web_page_read", output)

        messages.append({
            "role": "tool_result",
            "tool_name": "web_page_read",
            "tool_input": {"url": url, "focus": focus},
            "tool_output": output,
            "id": call_id,
        })

        tool_log.append({
            "id": call_id,
            "tool_name": "web_page_read",
            "tool_input": {"url": url, "focus": focus},
            "tool_output": output,
            "summary": summary,
            "duration_ms": duration_ms,
        })

        try:
            parsed = json.loads(output)
            if "error" not in parsed:
                existing_urls = {s.get("url") for s in sources}
                if url not in existing_urls:
                    sources.append({
                        "id": str(len(sources) + 1),
                        "title": title or (url.split("/")[-1][:80] or url[:80]),
                        "url": url,
                    })
                analysis = parsed.get("analysis", "")
                if analysis:
                    web_page_texts[url] = analysis
        except (json.JSONDecodeError, Exception):
            pass

        events.append({
            "type": "tool_result",
            "tool": "web_page_read",
            "id": call_id,
            "summary": summary,
            "details": _safe_details("web_page_read", output),
        })


def _summarize_batch_output(output: str) -> str:
    """Summarize the batch deep-read output."""
    try:
        data = json.loads(output)
        if "error" in data:
            return f"Error: {data['error'][:100]}"
        n = data.get("documents_analyzed", 0)
        return f"Deep-analyzed {n} documents from knowledge base"
    except (json.JSONDecodeError, Exception):
        return "Batch document analysis completed"


def _summarize_output(tool_name: str, output: str) -> str:
    """Create a brief one-line summary of a tool's output."""
    try:
        data = json.loads(output)
    except (json.JSONDecodeError, Exception):
        return output[:120] + "..." if len(output) > 120 else output

    if "error" in data:
        return f"Error: {data['error'][:100]}"

    if tool_name == "knowledge_base_search":
        total = data.get("total_results", 0)
        showing = data.get("showing", 0)
        results = data.get("results", [])
        if results:
            top_title = results[0].get("doc_title", "Unknown")
            return f"Found {total} results, showing top {showing}. Top hit: {top_title}"
        return f"Found {total} results"

    if tool_name == "web_search":
        count = data.get("total_results", 0)
        results = data.get("results", [])
        if results:
            return f"Found {count} web results. Top: {results[0].get('title', '')[:60]}"
        return f"Found {count} web results"

    if tool_name == "document_deep_read":
        s3_key = data.get("s3_key", "")
        return f"Analyzed document: {s3_key.split('/')[-1] if s3_key else 'unknown'}"

    if tool_name == "web_page_read":
        url = data.get("url", "")
        short_url = url[:60] + "..." if len(url) > 60 else url
        return f"Analyzed web page: {short_url}"

    if tool_name == "theory_of_change":
        sector = data.get("sector", "")
        return f"Generated theory of change for: {sector}"

    if tool_name == "intervention_finder":
        area = data.get("area", "")
        count = data.get("total_evidence_chunks", 0)
        return f"Analyzed interventions for '{area}' using {count} evidence chunks"

    if tool_name == "evidence_extractor":
        count = data.get("evidence_count", 0)
        return f"Extracted {count} pieces of structured evidence"

    if tool_name == "upload_analyzer":
        fname = data.get("filename", "unknown")
        return f"Analyzed uploaded file: {fname}"

    return str(output)[:120]


def _accumulate_context(
    tool_name: str,
    parsed: dict,
    chunks: list[dict],
    sources: list[dict],
    web_results: list[dict],
    deep_read_texts: dict,
    web_page_texts: dict,
) -> None:
    """Accumulate results into shared state for final answer assembly."""
    if tool_name == "knowledge_base_search":
        full_chunks = parsed.get("full_chunks") or parsed.get("results", [])
        seen_chunk_ids = {
            (c.get("s3_key", ""), c.get("chunk_id", ""))
            for c in chunks
        }
        for r in full_chunks:
            key = (r.get("s3_key", ""), r.get("chunk_id", ""))
            if key in seen_chunk_ids:
                continue
            seen_chunk_ids.add(key)
            chunks.append(r)
            if r.get("doc_title") and r.get("doc_title") != "Unknown":
                existing_keys = {s.get("s3_key") for s in sources}
                s3_key = r.get("s3_key", "")
                if s3_key and s3_key not in existing_keys:
                    sources.append({
                        "id": str(len(sources) + 1),
                        "title": r["doc_title"],
                        "s3_key": s3_key,
                    })

    elif tool_name == "web_search":
        full_results = parsed.get("full_results") or parsed.get("results", [])
        seen_urls = {w.get("url") for w in web_results if w.get("url")}
        for r in full_results:
            url = r.get("url", "")
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            web_results.append(r)

    elif tool_name == "document_deep_read":
        s3_key = parsed.get("s3_key", "")
        if s3_key:
            existing_keys = {s.get("s3_key") for s in sources}
            if s3_key not in existing_keys:
                sources.append({
                    "id": str(len(sources) + 1),
                    "title": s3_key.split("/")[-1],
                    "s3_key": s3_key,
                })
            analysis = parsed.get("analysis") or parsed.get("full_text") or ""
            if analysis:
                deep_read_texts[s3_key] = analysis

    elif tool_name == "web_page_read":
        url = parsed.get("url", "")
        if url:
            existing_urls = {s.get("url") for s in sources}
            if url not in existing_urls:
                sources.append({
                    "id": str(len(sources) + 1),
                    "title": parsed.get("title", "") or url.split("/")[-1][:80] or url[:80],
                    "url": url,
                })
            analysis = parsed.get("analysis") or parsed.get("content") or parsed.get("text") or ""
            if analysis:
                web_page_texts[url] = analysis

    elif tool_name == "upload_analyzer":
        # Treat the uploaded file as a first-class citable source. The
        # synthesizer later prepends these into kb_docs so the map stage
        # runs on `deep_read_texts[synthetic_key]` and emits proper [N]
        # citations anchored on the upload — not on accidentally-matched
        # KB documents.
        filename = (parsed.get("filename") or "").strip()
        analysis = (parsed.get("analysis") or "").strip()
        if filename and analysis and not parsed.get("error"):
            synthetic_key = f"upload://{filename}"
            existing_keys = {s.get("s3_key") for s in sources}
            if synthetic_key not in existing_keys:
                sources.append({
                    "id": str(len(sources) + 1),
                    "title": filename,
                    "s3_key": synthetic_key,
                    "is_upload": True,
                })
            deep_read_texts[synthetic_key] = analysis


_KB_SEARCH_PUBLIC_FIELDS = {"doc_title", "text_preview", "region", "country", "rank"}
_WEB_SEARCH_PUBLIC_FIELDS = {"title", "url", "snippet", "published_date"}
_INTERNAL_KEYS = {
    "s3_key", "score", "chunk_id", "sectors", "rrf_score",
    "filters_used", "filtered_count", "unfiltered_count",
    "source_engine", "estimated_tokens", "document_length",
}


def _sanitize_for_frontend(tool_name: str, data: dict) -> dict:
    """Strip internal/sensitive fields from tool output before sending to UI."""
    if tool_name == "knowledge_base_search":
        sanitized = {
            "total_results": data.get("total_results", 0),
            "showing": data.get("showing", 0),
        }
        results = data.get("results", [])
        clean_results = []
        for r in results[:10]:
            entry = {
                "rank": r.get("rank", ""),
                "doc_title": r.get("doc_title", "Unknown"),
                "text_preview": r.get("text_preview", "")[:300],
                "region": r.get("region", ""),
                "country": r.get("country", []),
            }
            s3_key = r.get("s3_key", "")
            if s3_key:
                entry["url"] = build_document_proxy_url(s3_key)
            clean_results.append(entry)
        sanitized["results"] = clean_results
        return sanitized

    if tool_name == "web_search":
        sanitized = {
            "total_results": data.get("total_results", 0),
            "query": data.get("query", ""),
        }
        results = data.get("results", [])
        clean_results = []
        for r in results[:10]:
            clean_results.append({
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("snippet", "")[:200],
                "published_date": r.get("published_date", ""),
            })
        sanitized["results"] = clean_results
        return sanitized

    if tool_name in ("document_deep_read", "web_page_read"):
        sanitized = {}
        analysis = data.get("analysis", "")
        if analysis:
            sanitized["analysis"] = analysis[:500] + "..." if len(analysis) > 500 else analysis
        if "error" in data:
            sanitized["error"] = data["error"]
        return sanitized

    if tool_name == "batch_document_analysis":
        sanitized = {
            "documents_analyzed": data.get("documents_analyzed", 0),
        }
        analysis = data.get("analysis", "")
        if analysis:
            sanitized["analysis_preview"] = analysis[:500] + "..."
        return sanitized

    for key in list(data.keys()):
        if key in _INTERNAL_KEYS:
            del data[key]
    return data


def _safe_details(tool_name: str, output: str) -> dict | str:
    """Parse output as JSON for the SSE event, sanitize, fallback to truncated string."""
    try:
        data = json.loads(output)
        return _sanitize_for_frontend(tool_name, data)
    except (json.JSONDecodeError, Exception):
        return output[:500] if len(output) > 500 else output
