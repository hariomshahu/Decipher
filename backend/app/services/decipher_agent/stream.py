"""
SSE stream wrapper for the Decipher Agent graph.

Iterates over LangGraph streaming events, extracts pending_events from
state updates, and yields them as SSE-compatible dicts.
"""

from __future__ import annotations

import json
import os
import queue as _queue
import re
import sys
import threading
import time
import traceback
import uuid
from typing import Generator

from app.services.decipher_agent.graph import get_compiled_graph
from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.tool_runner import clear_turn_cache
from app.services.decipher_agent.writer import clear_draft_cache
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


def _classify_graph_error(exc: BaseException) -> str:
    """Map an internal graph exception to a safe, user-facing message.

    We never surface raw exception text, stack frames, framework URLs, or
    library/module names to the UI. Full details are logged to stderr for
    engineering. The UI only gets a short, plain-English reason plus a
    gentle "try again / rephrase" nudge.
    """
    msg = str(exc) or ""
    low = msg.lower()

    if "recursion limit" in low or "graph_recursion_limit" in low:
        return (
            "I wasn't able to finalize an answer within the allowed steps. "
            "This can happen on very broad or ambiguous questions. Try "
            "narrowing the question, or re-upload the file if one was attached."
        )
    if isinstance(exc, TimeoutError) or "timeout" in low or "timed out" in low:
        return (
            "The request took too long to complete. Please try again — "
            "if it keeps happening, consider narrowing the question."
        )
    if "throttl" in low or "ratelimit" in low or "rate limit" in low or "too many requests" in low:
        return (
            "The service is currently busy. Please retry in a few seconds."
        )
    if "accessdenied" in low or "access denied" in low or "unauthorized" in low or "forbidden" in low:
        return (
            "I couldn't access one of the resources required to answer. "
            "Please try again or contact support if the issue persists."
        )
    if "no such key" in low or "nosuchkey" in low or "404" in low and "s3" in low:
        return (
            "One of the referenced documents is no longer available. "
            "Please try rephrasing or re-uploading the file."
        )
    return (
        "Something went wrong while building your answer. Please try again, "
        "or rephrase the question."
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

    # Generate turn_id up-front so we can still clear the per-turn tool
    # cache in the `finally` below even if prepare_node never runs (e.g.
    # the graph crashes before it). prepare_node will honor this value
    # rather than stamp its own.
    turn_id = uuid.uuid4().hex

    initial_state: DecipherAgentState = {
        "query": query.strip(),
        "history": history or [],
        "uploaded_files": uploaded_files_raw or [],
        "turn_id": turn_id,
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
    answer_yielded = False

    def _clean_and_build_answer_event(raw_answer: str, raw_sources: list[dict]) -> dict:
        """Apply the trailing-source/URL-leak scrubbing used on the final
        answer, then assemble the SSE answer event. Extracted so both the
        early-yield path (verifier-approved) and the late-yield fallback
        (empty answer, error) use identical post-processing."""
        cleaned = _TRAILING_SOURCES_RE.sub("", raw_answer or "")
        cleaned = _TRAILING_NUMBERED_REFS_RE.sub("", cleaned)
        cleaned = _INLINE_SOURCE_REFS_RE.sub("", cleaned)
        cleaned = _S3_KEY_LEAK_RE.sub("", cleaned)
        cleaned = _URL_LEAK_RE.sub("", cleaned)
        cleaned = cleaned.rstrip()
        return {
            "type": "answer",
            "content": cleaned,
            "sources": _enrich_sources_with_urls(raw_sources or []),
        }

    # SSE heartbeat cadence. A single Nova call from the writer or
    # critic can block the graph for 25-40 s with no pending_events,
    # which trips idle timeouts on any proxy in front of uvicorn
    # (AWS ALB default 60 s, CloudFront origin read default 30 s,
    # corporate reverse proxies as low as 15 s). We run `graph.stream`
    # in a background thread and emit a `{"type":"heartbeat"}` event
    # whenever the queue is idle for this many seconds so *something*
    # keeps flowing on the wire. The frontend ignores unknown event
    # types (see ChatView.jsx switch), so this is backward-compatible.
    heartbeat_s = 10.0
    try:
        heartbeat_s = float(
            os.environ.get("DECIPHER_SSE_HEARTBEAT_S", "10")
        )
    except (TypeError, ValueError):
        heartbeat_s = 10.0

    # Outer try/finally guarantees we drop the per-turn tool cache on
    # every exit path (success, graph exception, early caller break via
    # GeneratorExit). Without this, _TURN_CACHE in tool_runner would leak
    # one entry per turn and gradually grow.
    try:
        try:
            # Producer thread pumps LangGraph updates into a queue so
            # the generator loop below can interleave heartbeat yields
            # between graph events. `graph.stream` itself is
            # synchronous and has no cancellation hook — if the caller
            # GeneratorExits early we simply orphan the thread (it's a
            # daemon), accepting that in-flight Nova calls still
            # complete. Matches the pre-existing non-cancellable
            # behavior, just with heartbeats layered on top.
            event_q: _queue.Queue = _queue.Queue()
            _GRAPH_DONE = object()
            _GRAPH_ERROR = object()

            def _producer() -> None:
                try:
                    for ev in graph.stream(initial_state, stream_mode="updates"):
                        event_q.put(("event", ev))
                except BaseException as _e:
                    event_q.put((_GRAPH_ERROR, _e))
                else:
                    event_q.put((_GRAPH_DONE, None))

            threading.Thread(
                target=_producer,
                name=f"decipher-graph-{turn_id[:6]}",
                daemon=True,
            ).start()

            while True:
                try:
                    kind, payload = event_q.get(timeout=heartbeat_s)
                except _queue.Empty:
                    # No graph events in `heartbeat_s` — keep the wire
                    # warm. `ts` lets the UI compute latency if it
                    # cares; ignoring the field is fine.
                    yield {"type": "heartbeat", "ts": int(time.time() * 1000)}
                    continue

                if kind is _GRAPH_DONE:
                    break
                if kind is _GRAPH_ERROR:
                    raise payload  # re-raise into the outer except
                event = payload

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

                    # Yield the answer event the moment the verifier approves
                    # (or hits budget-exhausted, which also stamps verdict=pass),
                    # so the user sees the final text while the followups node
                    # is still doing its ~2 s Nova call. Clarifier also produces
                    # a terminal answer and routes directly to followups.
                    if (
                        not answer_yielded
                        and final_state.get("answer")
                        and node_name in ("verifier", "critic", "clarifier")
                    ):
                        report = state_update.get("verification_report") or {}
                        verdict = report.get("verdict", "")
                        legacy_verdict = state_update.get("critic_verdict", "")
                        if (
                            node_name == "clarifier"
                            or verdict == "pass"
                            or legacy_verdict == "pass"
                        ):
                            yield _clean_and_build_answer_event(
                                final_state["answer"],
                                final_state.get("sources", []),
                            )
                            answer_yielded = True

        except Exception as e:
            # FULL detail to stderr only (includes class name + stack frames).
            # This is what operators need when debugging. The UI gets a safe
            # generic message via _classify_graph_error() — never raw text,
            # never framework URLs, never stack frames.
            tb = traceback.format_exc()
            sys.stderr.write(
                f"[decipher.stream] graph error: "
                f"{type(e).__name__}: {e}\n{tb}\n"
            )
            sys.stderr.flush()

            # If we already yielded a valid answer to the UI, the failure
            # happened in a post-answer node (e.g. follow-ups). Do NOT pop
            # a scary error banner on top of a working answer — just close
            # the stream cleanly. Operators still see the full trace above.
            if answer_yielded:
                yield {"type": "done"}
                return

            yield {
                "type": "error",
                "message": _classify_graph_error(e),
            }
            yield {"type": "done"}
            return

        if not answer_yielded:
            raw_answer = final_state.get("answer", "")
            if raw_answer:
                yield _clean_and_build_answer_event(
                    raw_answer, final_state.get("sources", []),
                )
            else:
                yield {
                    "type": "answer",
                    "content": (
                        "I wasn't able to find a satisfactory answer. "
                        "Please try rephrasing your question."
                    ),
                    "sources": [],
                }

        followups = final_state.get("followup_questions", [])
        if followups:
            yield {"type": "followup_questions", "questions": followups}

        yield {"type": "done"}
    finally:
        clear_turn_cache(turn_id)
        clear_draft_cache(turn_id)
