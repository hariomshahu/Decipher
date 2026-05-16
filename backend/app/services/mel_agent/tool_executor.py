"""
MEL agent tool executor — executes tool calls produced by the researcher
node in parallel, then folds the outputs into kb_chunks / web_results /
source_registry on state.
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.services.mel_agent.state import MelAgentState, ToolCallRecord
from app.services.mel_agent.tools import MEL_TOOL_REGISTRY


_MAX_PARALLEL_TOOLS = 6


def tool_executor_node(state: MelAgentState) -> dict:
    messages = state.get("messages", []) or []
    last_msg = messages[-1] if messages else {}
    tool_calls = []
    if isinstance(last_msg, dict) and last_msg.get("role") == "agent_action":
        tool_calls = last_msg.get("tool_calls", []) or []

    if not tool_calls:
        return {}

    accumulated_kb: list[dict] = list(state.get("kb_chunks", []) or [])
    accumulated_web: list[dict] = list(state.get("web_results", []) or [])

    new_messages: list[dict] = []
    new_tool_log: list[ToolCallRecord] = []
    events: list[dict] = []

    # --- Phase 1: prep + announce ----------------------------------------
    prepped: list[dict] = []
    for tc in tool_calls:
        tool_name = tc.get("tool_name", "") or ""
        tool_input = tc.get("tool_input", {}) or {}
        if not isinstance(tool_input, dict):
            tool_input = {}
        tool_fn = MEL_TOOL_REGISTRY.get(tool_name)
        call_id = tc.get("id") or f"mel-{uuid.uuid4().hex[:8]}"
        prepped.append({
            "call_id": call_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "tool_fn": tool_fn,
        })
        events.append({
            "type": "tool_call",
            "tool": tool_name,
            "id": call_id,
            "summary": _describe_call(tool_name, tool_input),
        })

    # --- Phase 2: execute (parallel) -------------------------------------
    results: list[tuple] = [None] * len(prepped)

    def _exec_one(idx: int) -> None:
        p = prepped[idx]
        if not p["tool_fn"]:
            results[idx] = (
                json.dumps({"error": f"Unknown tool: {p['tool_name']}"}),
                0,
            )
            return
        t0 = time.perf_counter()
        try:
            output = p["tool_fn"](p["tool_input"])
        except Exception as e:
            sys.stderr.write(
                f"[mel.tool_executor] {p['tool_name']} crashed: {e}\n"
            )
            sys.stderr.flush()
            output = json.dumps({"error": str(e)})
        duration_ms = int((time.perf_counter() - t0) * 1000)
        if not isinstance(output, str):
            try:
                output = json.dumps(output)
            except (TypeError, ValueError):
                output = str(output)
        results[idx] = (output, duration_ms)

    if len(prepped) == 1:
        _exec_one(0)
    elif prepped:
        max_workers = min(_MAX_PARALLEL_TOOLS, len(prepped))
        with ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="mel-tool",
        ) as ex:
            futures = {ex.submit(_exec_one, i): i for i in range(len(prepped))}
            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    fut.result()
                except Exception as e:
                    sys.stderr.write(
                        f"[mel.tool_executor] worker crashed for "
                        f"{prepped[idx]['tool_name']}: {e}\n"
                    )
                    sys.stderr.flush()
                    results[idx] = (json.dumps({"error": str(e)}), 0)

    # --- Phase 3: reduce -------------------------------------------------
    for p, res in zip(prepped, results):
        call_id = p["call_id"]
        tool_name = p["tool_name"]
        tool_input = p["tool_input"]
        output, duration_ms = res

        summary = _summarize(tool_name, output)
        try:
            parsed = json.loads(output)
        except (json.JSONDecodeError, TypeError):
            parsed = None

        if isinstance(parsed, dict):
            if tool_name == "knowledge_base_search":
                _accumulate_kb(parsed, accumulated_kb)
            elif tool_name == "web_search":
                _accumulate_web(parsed, accumulated_web)

        new_messages.append({
            "role": "tool_result",
            "id": call_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "tool_output": output,
            "summary": summary,
        })
        new_tool_log.append({
            "id": call_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "tool_output": output[:4000],  # cap log size
            "summary": summary,
            "duration_ms": duration_ms,
        })
        events.append({
            "type": "tool_result",
            "tool": tool_name,
            "id": call_id,
            "summary": summary,
        })

    out: dict = {
        "messages": new_messages,
        "tool_calls_log": new_tool_log,
        "pending_events": events,
    }
    if accumulated_kb:
        out["kb_chunks"] = accumulated_kb
    if accumulated_web:
        out["web_results"] = accumulated_web
    return out


# ---------------------------------------------------------------------------
# Result accumulation
# ---------------------------------------------------------------------------

def _stable_chunk_id(chunk: dict) -> str:
    """Mirror knowledge_search.py — stable dedup key from Pinecone metadata."""
    vid = chunk.get("id", "")
    if vid:
        return vid
    meta = chunk.get("metadata", {}) or {}
    s3_key = meta.get("s3_key", "")
    chunk_id = meta.get("chunk_id", "")
    if s3_key and chunk_id != "":
        return f"{s3_key}:{chunk_id}"
    return (meta.get("chunk_text", "") or "")[:200]


def _accumulate_kb(parsed: dict, sink: list[dict]) -> None:
    """Append unique KB chunks (prefer `full_chunks` if present, else `results`)."""
    seen_ids = {_stable_chunk_id(c) for c in sink}
    raw = parsed.get("full_chunks") or parsed.get("results") or []
    for r in raw:
        if not isinstance(r, dict):
            continue
        # The flat `_format_chunks` payload doesn't include `metadata`, so
        # synthesize one from the top-level fields so downstream code can
        # uniformly read chunk["metadata"][...].
        if "metadata" not in r:
            r = dict(r)
            r["metadata"] = {
                "s3_key": r.get("s3_key", ""),
                "title": r.get("doc_title", "Untitled"),
                "chunk_id": r.get("chunk_id", ""),
                "chunk_text": r.get("chunk_text", "") or r.get("text_preview", ""),
                "region": r.get("region", ""),
                "country": r.get("country", []),
                "sectors": r.get("sectors", ""),
            }
        cid = _stable_chunk_id(r)
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        sink.append(r)


def _accumulate_web(parsed: dict, sink: list[dict]) -> None:
    seen_urls = {w.get("url", "") for w in sink}
    raw = parsed.get("full_results") or parsed.get("results") or []
    for r in raw:
        if not isinstance(r, dict):
            continue
        url = (r.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        sink.append(r)


# ---------------------------------------------------------------------------
# Summaries / call descriptions
# ---------------------------------------------------------------------------

def _describe_call(tool_name: str, tool_input: dict) -> str:
    if tool_name == "knowledge_base_search":
        q = (tool_input.get("query") or "").strip()
        return f"Searching knowledge base for: {q[:120]}"
    if tool_name == "web_search":
        q = (tool_input.get("query") or "").strip()
        cat = tool_input.get("category", "general")
        return f"Searching the web ({cat}) for: {q[:120]}"
    if tool_name == "web_page_read":
        url = (tool_input.get("url") or "").strip()
        return f"Reading page: {url[:120]}"
    if tool_name == "evidence_extractor":
        rq = (tool_input.get("research_question") or "").strip()
        return f"Extracting evidence for: {rq[:120]}"
    return f"Calling {tool_name}"


def _summarize(tool_name: str, output: str) -> str:
    try:
        data = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        return f"{tool_name} -> {(output or '')[:120]}"
    if not isinstance(data, dict):
        return f"{tool_name} -> {str(data)[:120]}"
    if "error" in data:
        return f"{tool_name} error: {str(data['error'])[:160]}"
    if tool_name == "knowledge_base_search":
        total = data.get("total_results") or len(data.get("results", []))
        return f"KB search: {total} chunk(s)"
    if tool_name == "web_search":
        total = data.get("total_results") or len(data.get("results", []))
        return f"Web search: {total} result(s)"
    if tool_name == "web_page_read":
        return f"Page analyzed ({data.get('content_length', 0)} chars)"
    if tool_name == "evidence_extractor":
        return f"Evidence extractor: {data.get('evidence_count', 0)} item(s)"
    return f"{tool_name} done"
