"""
SSE stream wrapper for the Decipher Agent graph.

Iterates over LangGraph streaming events, extracts pending_events from
state updates, and yields them as SSE-compatible dicts.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Generator

from app.services.decipher_agent.graph import get_compiled_graph
from app.services.decipher_agent.state import DecipherAgentState
from app.services.file_processing import build_document_proxy_url


SSE = dict

_TRAILING_SOURCES_RE = re.compile(
    r'\n{1,3}#{0,4}\s*(?:Sources|References|Bibliography|Works Cited|Source List'
    r'|For more (?:detailed )?information.*?(?:sources|references))'
    r'\s*:?\s*\n.*',
    re.IGNORECASE | re.DOTALL,
)

_TRAILING_NUMBERED_REFS_RE = re.compile(
    r'(?:\n\s*\[\d+\]\s+[^\n]+){2,}$',
)

_INLINE_SOURCE_REFS_RE = re.compile(
    r'\n\s*\[\d+\]\s+[^\n]*(?:s3_key:|docs/|url:\s*https?://)[^\n]*',
)

_S3_KEY_LEAK_RE = re.compile(
    r'\(s3_key:\s*[^\)]+\)',
)

_URL_LEAK_RE = re.compile(
    r'\(url:\s*https?://[^\)]+\)',
)


def _enrich_sources_with_urls(sources: list[dict]) -> list[dict]:
    """Add document proxy URLs to knowledge base sources."""
    enriched = []
    for src in sources:
        src = dict(src)
        s3_key = src.get("s3_key", "")
        if s3_key and not src.get("url"):
            src["url"] = build_document_proxy_url(s3_key)
        enriched.append(src)
    return enriched


def run_decipher_agent(
    query: str,
    history: list[dict],
    uploaded_files_raw: list[dict],
) -> Generator[SSE, None, None]:
    """
    Main entry point for the Decipher Agent. Drop-in replacement for
    generate_chat_events() with the same SSE event protocol (plus new
    event types for tool-use UI).
    """
    if not query or not query.strip():
        yield {"type": "error", "message": "Please provide a question."}
        yield {"type": "done"}
        return

    graph = get_compiled_graph()

    initial_state: DecipherAgentState = {
        "query": query.strip(),
        "history": history or [],
        "uploaded_files": uploaded_files_raw or [],
        "messages": [],
        "tool_calls_log": [],
        "iteration": 0,
        "retrieved_chunks": [],
        "sources": [],
        "web_results": [],
        "evidence": [],
        "deep_read_texts": {},
        "web_page_texts": {},
        "sub_questions": [],
        "outline_hints": [],
        "mapped_sources": [],
        "answer": "",
        "followup_questions": [],
        "pending_events": [],
    }

    final_state: dict = {}

    try:
        for event in graph.stream(initial_state, stream_mode="updates"):
            for node_name, state_update in event.items():
                if not isinstance(state_update, dict):
                    continue

                pending = state_update.get("pending_events", [])
                for evt in pending:
                    yield evt

                if state_update.get("answer"):
                    final_state["answer"] = state_update["answer"]
                if state_update.get("sources"):
                    final_state["sources"] = state_update["sources"]
                if state_update.get("followup_questions"):
                    final_state["followup_questions"] = state_update["followup_questions"]

    except Exception as e:
        sys.stderr.write(f"Decipher Agent graph error: {e}\n")
        sys.stderr.flush()
        yield {
            "type": "error",
            "message": f"An error occurred while processing your request: {e}",
        }
        yield {"type": "done"}
        return

    answer = final_state.get("answer", "")
    answer = _TRAILING_SOURCES_RE.sub("", answer)
    answer = _TRAILING_NUMBERED_REFS_RE.sub("", answer)
    answer = _INLINE_SOURCE_REFS_RE.sub("", answer)
    answer = _S3_KEY_LEAK_RE.sub("", answer)
    answer = _URL_LEAK_RE.sub("", answer)
    answer = answer.rstrip()
    sources = _enrich_sources_with_urls(final_state.get("sources", []))
    followups = final_state.get("followup_questions", [])

    if answer:
        yield {
            "type": "answer",
            "content": answer,
            "sources": sources,
        }
    else:
        yield {
            "type": "answer",
            "content": "I wasn't able to find a satisfactory answer. Please try rephrasing your question.",
            "sources": [],
        }

    if followups:
        yield {"type": "followup_questions", "questions": followups}

    yield {"type": "done"}
