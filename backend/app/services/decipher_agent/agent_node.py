"""
Agent node -- the ReAct "brain" of the Decipher Agent.

Calls Nova Pro with the full conversation context and tool results.
The LLM decides either to call more tools or produce a final answer.
"""

from __future__ import annotations

import json
import sys
import uuid

import re

from app.services.llm import call_nova_pro, parse_json_response
from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.prompts import (
    build_system_prompt,
    build_agent_prompt,
)

MAX_ITERATIONS = 5

_REALTIME_QUERY_RE = re.compile(
    r'\b(current weather|weather today|weather now|weather in|'
    r'stock price|live score|right now|current temperature|'
    r'today.s weather|forecast today)\b',
    re.IGNORECASE,
)


def _normalize_title(title: str) -> str:
    """Lowercase, strip whitespace and trailing ellipsis for fuzzy matching."""
    t = title.strip().lower().rstrip(".")
    if t.endswith("..."):
        t = t[:-3]
    return t


def _merge_sources(
    llm_sources: list[dict],
    accumulated_sources: list[dict],
) -> list[dict]:
    """Enrich LLM-curated sources with s3_keys from tool-accumulated sources.

    The LLM often only outputs web-style sources. This merges in the s3_key
    from the accumulated KB sources when titles match, and appends any KB
    sources the LLM missed entirely (up to a reasonable total).
    """
    if not accumulated_sources:
        return llm_sources

    kb_by_title: dict[str, dict] = {}
    kb_by_key: dict[str, dict] = {}
    for src in accumulated_sources:
        s3_key = src.get("s3_key", "")
        if s3_key:
            title = src.get("title", src.get("doc_title", ""))
            if title:
                kb_by_title[_normalize_title(title)] = src
            kb_by_key[s3_key] = src

    merged: list[dict] = []
    seen_keys: set[str] = set()
    seen_urls: set[str] = set()

    for src in llm_sources:
        src = dict(src)
        title_norm = _normalize_title(src.get("title", ""))

        if not src.get("s3_key") and title_norm in kb_by_title:
            kb_match = kb_by_title[title_norm]
            src["s3_key"] = kb_match["s3_key"]
            if "url" in src and src.get("s3_key"):
                del src["url"]

        if src.get("s3_key"):
            seen_keys.add(src["s3_key"])
        if src.get("url"):
            seen_urls.add(src["url"])
        merged.append(src)

    kb_missing = [
        s for s in accumulated_sources
        if s.get("s3_key") and s["s3_key"] not in seen_keys
    ]
    if kb_missing and len(merged) < 12:
        next_id = len(merged) + 1
        for kb_src in kb_missing[:5]:
            merged.append({
                "id": str(next_id),
                "title": kb_src.get("title", kb_src.get("doc_title", "")),
                "s3_key": kb_src["s3_key"],
            })
            next_id += 1

    return merged


def agent_node(state: DecipherAgentState) -> dict:
    """
    The agent LLM node. Examines state and decides:
      - tool_calls -> route to tool_executor
      - final_answer -> route to followups/END
    """
    iteration = state.get("iteration", 0)
    query = state.get("query", "")
    history_summary = state.get("history_summary", "")
    uploaded_files = state.get("uploaded_files", [])
    messages = state.get("messages", [])

    upload_summaries = ""
    if uploaded_files:
        parts = []
        for uf in uploaded_files:
            fname = uf.get("filename", "unknown")
            fid = uf.get("file_id", uf.get("id", ""))
            parts.append(f"- {fname} (id: {fid})")
        upload_summaries = "\n".join(parts)

    tool_results = []
    for msg in messages:
        if msg.get("role") == "tool_result":
            tool_results.append(msg)

    force_answer = iteration >= MAX_ITERATIONS
    user_prompt = build_agent_prompt(
        query=query,
        history_text=history_summary,
        upload_summaries=upload_summaries,
        tool_results=tool_results if tool_results else None,
    )

    if force_answer:
        user_prompt += (
            "\n\nIMPORTANT: You have reached the maximum number of tool-calling "
            "rounds. You MUST provide a final_answer now using whatever information "
            "you have gathered."
        )
    elif tool_results:
        has_web_page_read = any(
            tr.get("tool_name") == "web_page_read" for tr in tool_results
        )
        is_realtime = bool(_REALTIME_QUERY_RE.search(query))

        if is_realtime and not has_web_page_read:
            user_prompt += (
                f"\n\nNote: This is iteration {iteration + 1} of {MAX_ITERATIONS}. "
                "IMPORTANT: This is a real-time data query. The web_search snippets "
                "are likely STALE. You MUST call web_page_read on the most relevant "
                "URL from the web_search results to get ACTUAL current data before "
                "producing your final_answer. Do NOT answer using only search snippets."
            )
        else:
            has_web_search = any(
                tr.get("tool_name") == "web_search" for tr in tool_results
            )
            has_kb_search = any(
                tr.get("tool_name") == "knowledge_base_search" for tr in tool_results
            )
            only_searches = all(
                tr.get("tool_name") in ("web_search", "knowledge_base_search")
                for tr in tool_results
            )

            if iteration == 1 and only_searches and has_web_search:
                user_prompt += (
                    f"\n\nNote: This is iteration {iteration + 1} of {MAX_ITERATIONS}. "
                    f"You have search results from {len(tool_results)} tool call(s). "
                    "BEFORE answering: review the web_search results for authoritative sources "
                    "(Brookings, WHO, World Bank, BBC, Reuters, major journals, UN agencies). "
                    "If you see 2-3 high-quality URLs, call web_page_read on them NOW to extract "
                    "specific data, statistics, and expert analysis. This will make your answer "
                    "data-rich instead of a generic summary. Do NOT repeat searches you already did."
                )
            else:
                user_prompt += (
                    f"\n\nNote: This is iteration {iteration + 1} of {MAX_ITERATIONS}. "
                    f"You have already received results from {len(tool_results)} tool call(s). "
                    "You should now produce a comprehensive final_answer drawing from ALL your "
                    "tool results. Do NOT call the same tool again with a slightly different query."
                )

    system_prompt = build_system_prompt()

    try:
        raw_response = call_nova_pro(
            user_prompt,
            system_prompt=system_prompt,
            max_tokens=5000,
            temperature=0.5,
        )
    except Exception as e:
        sys.stderr.write(f"Agent LLM call failed: {e}\n")
        return {
            "answer": f"I encountered an error while processing your request: {e}",
            "pending_events": [
                {"type": "error", "message": f"Agent error: {e}"}
            ],
        }

    try:
        parsed = parse_json_response(raw_response)
        if not isinstance(parsed, dict):
            parsed = {"final_answer": str(parsed), "sources": []}
    except (json.JSONDecodeError, ValueError, Exception) as e:
        sys.stderr.write(f"[agent] JSON parse failed: {e}\nRaw (first 300): {raw_response[:300]}\n")
        sys.stderr.flush()
        fallback = raw_response
        fa_match = re.search(r'"final_answer"\s*:\s*"', fallback)
        if fa_match:
            start = fa_match.end()
            depth = 0
            i = start
            while i < len(fallback):
                ch = fallback[i]
                if ch == '\\':
                    i += 2
                    continue
                if ch == '"' and depth == 0:
                    fallback = fallback[start:i]
                    break
                i += 1
            else:
                fallback = fallback[start:start + 4000]
            fallback = fallback.replace('\\"', '"').replace('\\n', '\n')
        parsed = {"final_answer": fallback, "sources": []}

    thinking = parsed.get("thinking", "")
    events: list[dict] = []

    if thinking:
        events.append({
            "type": "thinking",
            "step": f"Step {iteration + 1}",
            "reasoning": thinking,
        })

    if "final_answer" in parsed and not force_answer_needs_tools(parsed):
        sources = _merge_sources(parsed.get("sources", []), state.get("sources", []))
        return {
            "answer": parsed["final_answer"],
            "sources": sources,
            "messages": [{
                "role": "assistant",
                "content": parsed["final_answer"],
            }],
            "iteration": iteration + 1,
            "pending_events": events,
        }

    tool_calls = parsed.get("tool_calls", [])
    if not tool_calls:
        answer = parsed.get("final_answer", raw_response)
        sources = _merge_sources(parsed.get("sources", []), state.get("sources", []))
        return {
            "answer": answer,
            "sources": sources,
            "messages": [{"role": "assistant", "content": answer}],
            "iteration": iteration + 1,
            "pending_events": events,
        }

    _DETAIL_RE = re.compile(
        r'\b(more details?|detailed|in detail|details?|analysis|elaborate|in depth|deeper|expand on|tell me more|explain further|as much detail)\b',
        re.IGNORECASE,
    )
    is_detail_request = bool(_DETAIL_RE.search(query))
    max_calls = 10 if is_detail_request else 3
    if len(tool_calls) > max_calls:
        tool_calls = tool_calls[:max_calls]

    formatted_calls = []
    for tc in tool_calls:
        call_id = str(uuid.uuid4())[:8]
        tool_name = tc.get("tool", tc.get("tool_name", "unknown"))
        tool_input = tc.get("input", tc.get("tool_input", {}))
        formatted_calls.append({
            "id": call_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
        })
        events.append({
            "type": "tool_call",
            "tool": tool_name,
            "input": tool_input,
            "id": call_id,
        })

    return {
        "messages": [{
            "role": "agent_action",
            "tool_calls": formatted_calls,
        }],
        "iteration": iteration + 1,
        "pending_events": events,
    }


def force_answer_needs_tools(parsed: dict) -> bool:
    """Check if parsed response has both final_answer and tool_calls (prefer answer)."""
    return "tool_calls" in parsed and parsed.get("tool_calls")


def route_agent_output(state: DecipherAgentState) -> str:
    """Conditional edge: route to 'tools' or 'answer' based on agent output."""
    if state.get("answer"):
        return "answer"

    messages = state.get("messages", [])
    if messages:
        last = messages[-1]
        if isinstance(last, dict) and last.get("role") == "agent_action":
            return "tools"

    return "answer"
