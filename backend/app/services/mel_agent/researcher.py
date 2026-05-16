"""
Researcher node — ReAct loop. Each tick the LLM either proposes more tool
calls or signals that research is complete.

The first tick is "primed": if the planner said must_search_kb / must_search_web
is True and we haven't searched that source yet, we force the FIRST tool batch
to include at least one of each — guarantees the writer always has both KB and
web evidence (the entire reason this agent exists).
"""

from __future__ import annotations

import sys
import uuid

from app.services.llm import call_nova_pro_structured
from app.services.mel_agent.prompts import (
    RESEARCHER_SYSTEM_PROMPT,
    build_researcher_prompt,
)
from app.services.mel_agent.schemas import RESEARCHER_SCHEMA
from app.services.mel_agent.state import MelAgentState


MAX_ITERATIONS = 5


def researcher_node(state: MelAgentState) -> dict:
    program_info = state.get("program_info", {}) or {}
    intent_plan = state.get("intent_plan", {}) or {}
    messages = state.get("messages", []) or []
    iteration = int(state.get("iteration", 0) or 0)
    kb_chunks = state.get("kb_chunks", []) or []
    web_results = state.get("web_results", []) or []

    events: list[dict] = []

    # Hard cap: even if the LLM keeps asking for tools, stop after MAX.
    if iteration >= MAX_ITERATIONS:
        events.append({
            "type": "status",
            "message": (
                f"Research budget reached ({MAX_ITERATIONS} iterations). "
                f"Proceeding with {len(kb_chunks)} KB chunk(s) and "
                f"{len(web_results)} web result(s)."
            ),
        })
        return {"pending_events": events}

    must_kb = bool(intent_plan.get("must_search_kb", True))
    must_web = bool(intent_plan.get("must_search_web", True))
    has_kb = len(kb_chunks) > 0
    has_web = len(web_results) > 0

    # On the first tick, force a KB + web pass directly from the planner's
    # query lists. This is faster (no LLM round-trip just to call the obvious
    # tools), cheaper, and guarantees the writer sees both sources.
    if iteration == 0:
        primed_calls = _build_primed_calls(intent_plan, must_kb, must_web)
        if primed_calls:
            events.append({
                "type": "status",
                "message": (
                    f"Research iteration 1: kicking off {len(primed_calls)} "
                    "parallel search(es) (KB + web)..."
                ),
            })
            return _emit_tool_calls(primed_calls, iteration, events)

    # Subsequent ticks: ask the LLM to pick the next move.
    history = [m for m in messages if isinstance(m, dict)]
    prompt = build_researcher_prompt(
        program_info=program_info,
        intent_plan=intent_plan,
        history=history,
        kb_count=len(kb_chunks),
        web_count=len(web_results),
        tool_count=iteration,
        max_iterations=MAX_ITERATIONS,
    )

    try:
        decision = call_nova_pro_structured(
            prompt,
            json_schema=RESEARCHER_SCHEMA,
            system_prompt=RESEARCHER_SYSTEM_PROMPT,
            max_tokens=900,
            temperature=0.2,
        )
    except Exception as e:
        sys.stderr.write(
            f"[mel.researcher] Nova call failed, ending research: {e}\n"
        )
        sys.stderr.flush()
        events.append({
            "type": "status",
            "message": "Research call failed; proceeding with collected evidence.",
        })
        return {"pending_events": events}

    action = (decision.get("action") or "done").strip()
    if action == "done":
        # Safety: if the LLM tries to bail before either source has been
        # touched and the planner asked for both, force one more pass.
        if must_kb and not has_kb:
            forced = _kb_calls(intent_plan, limit=1)
            if forced:
                events.append({
                    "type": "status",
                    "message": "Forcing one knowledge-base search before writing.",
                })
                return _emit_tool_calls(forced, iteration, events)
        if must_web and not has_web:
            forced = _web_calls(intent_plan, limit=1)
            if forced:
                events.append({
                    "type": "status",
                    "message": "Forcing one web search before writing.",
                })
                return _emit_tool_calls(forced, iteration, events)
        events.append({
            "type": "status",
            "message": (
                f"Research complete: {len(kb_chunks)} KB chunk(s), "
                f"{len(web_results)} web result(s)."
            ),
        })
        return {"pending_events": events}

    # action == "tools"
    raw_calls = decision.get("tool_calls") or []
    sanitized = _sanitize_calls(raw_calls)
    if not sanitized:
        events.append({
            "type": "status",
            "message": "No actionable tool calls proposed; finalizing research.",
        })
        return {"pending_events": events}

    events.append({
        "type": "status",
        "message": (
            f"Research iteration {iteration + 1}: dispatching {len(sanitized)} "
            "tool call(s)..."
        ),
    })
    return _emit_tool_calls(sanitized, iteration, events)


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def route_researcher(state: MelAgentState) -> str:
    """Decide whether to dispatch tools, end research, or hard-stop."""
    iteration = int(state.get("iteration", 0) or 0)
    if iteration >= MAX_ITERATIONS:
        return "extract"

    messages = state.get("messages", []) or []
    if not messages:
        return "extract"
    last = messages[-1]
    if isinstance(last, dict) and last.get("role") == "agent_action":
        if last.get("tool_calls"):
            return "tools"
    return "extract"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_VALID_TOOLS = {
    "knowledge_base_search",
    "web_search",
    "web_page_read",
    "evidence_extractor",
}


def _sanitize_calls(raw_calls: list) -> list[dict]:
    out: list[dict] = []
    for c in raw_calls:
        if not isinstance(c, dict):
            continue
        name = (c.get("tool_name") or "").strip()
        if name not in _VALID_TOOLS:
            continue
        ti = c.get("tool_input") or {}
        if not isinstance(ti, dict):
            continue
        out.append({
            "tool_name": name,
            "tool_input": ti,
            "id": c.get("id") or f"mel-{uuid.uuid4().hex[:8]}",
        })
        if len(out) >= 4:
            break
    return out


def _build_primed_calls(intent_plan: dict, must_kb: bool, must_web: bool) -> list[dict]:
    primed: list[dict] = []
    if must_kb:
        primed.extend(_kb_calls(intent_plan, limit=2))
    if must_web:
        primed.extend(_web_calls(intent_plan, limit=2))
    return primed


def _kb_calls(intent_plan: dict, limit: int) -> list[dict]:
    out: list[dict] = []
    for q in (intent_plan.get("kb_search_queries") or [])[:limit]:
        q = (q or "").strip()
        if not q:
            continue
        out.append({
            "tool_name": "knowledge_base_search",
            "tool_input": {"query": q},
            "id": f"mel-{uuid.uuid4().hex[:8]}",
        })
    return out


def _web_calls(intent_plan: dict, limit: int) -> list[dict]:
    out: list[dict] = []
    for entry in (intent_plan.get("web_search_topics") or [])[:limit]:
        if not isinstance(entry, dict):
            continue
        q = (entry.get("query") or "").strip()
        cat = entry.get("category") or "general"
        if not q:
            continue
        out.append({
            "tool_name": "web_search",
            "tool_input": {"query": q, "category": cat},
            "id": f"mel-{uuid.uuid4().hex[:8]}",
        })
    return out


def _emit_tool_calls(
    calls: list[dict],
    iteration: int,
    events: list[dict],
) -> dict:
    return {
        "messages": [{
            "role": "agent_action",
            "tool_calls": calls,
        }],
        "iteration": iteration + 1,
        "pending_events": events,
    }
