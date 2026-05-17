"""
LangGraph StateGraph for the MEL agent.

Three entry-mode topologies live in ONE compiled graph; the prepare node
seeds `state["mode"]` and the conditional edge after `prepare` routes:

    mode = "generate"        -> planner -> researcher loop -> extractor
                                -> section_loop -> verifier -> finalize
    mode = "patch_section"   -> section_loop (target_section only)
                                -> verifier (light) -> finalize
    mode = "chat_followup"   -> chat_planner -> patch_loop (1..N sections)
                                -> verifier (light) -> finalize

The section_loop is implemented with a `dispatcher` node that picks the
next section to write and routes either back to `section_writer` or
forward to the verifier.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone

from langgraph.graph import StateGraph, END

from app.services.mel_agent.state import MelAgentState, SECTION_ORDER
from app.services.mel_agent.prepare import prepare_node
from app.services.mel_agent.planner import planner_node, chat_planner_node
from app.services.mel_agent.researcher import (
    researcher_node, route_researcher, MAX_ITERATIONS,
)
from app.services.mel_agent.tool_executor import tool_executor_node
from app.services.mel_agent.data_extractor import data_extractor_node
from app.services.mel_agent.section_writer import section_writer_node
from app.services.mel_agent.verifier import (
    verifier_node, route_verifier, MAX_REFINEMENT_CYCLES,
)


# ---------------------------------------------------------------------------
# Routing functions
# ---------------------------------------------------------------------------

def route_after_prepare(state: MelAgentState) -> str:
    mode = state.get("mode", "generate")
    if mode == "patch_section":
        # Skip planner + researcher; jump straight to writing the requested
        # section using the prior plan's source registry / extracted data.
        return "section_dispatcher"
    if mode == "chat_followup":
        return "chat_planner"
    return "planner"


def route_after_chat_planner(state: MelAgentState) -> str:
    intent = state.get("intent_plan") or {}
    sections = intent.get("sections_to_patch") or []
    if not sections:
        return "finalize"
    return "section_dispatcher"


def route_section_dispatcher(state: MelAgentState) -> str:
    mode = state.get("mode", "generate")

    if mode == "patch_section":
        target = state.get("target_section") or ""
        if state.get("_patch_done"):
            return "verifier"
        if target in SECTION_ORDER:
            return "section_writer"
        return "verifier"

    if mode == "chat_followup":
        # The dispatcher node sets target_section iff it just popped a
        # patch off `_chat_queue`. When the queue is exhausted it clears
        # target_section to "" — that's our cue to fall through to the
        # verifier. (Previously this routed off `_refine_queue`, which is
        # never populated in chat_followup mode, so the writer was always
        # skipped and the user's follow-up silently did nothing.)
        target = state.get("target_section") or ""
        if target in SECTION_ORDER:
            return "section_writer"
        return "verifier"

    # generate mode: walk SECTION_ORDER, then drain queue from refinement.
    next_section = _next_generate_section(state)
    if next_section is None:
        return "verifier"
    return "section_writer"


def section_dispatcher_node(state: MelAgentState) -> dict:
    """Choose the next section to write (or signal verifier-time)."""
    mode = state.get("mode", "generate")

    if mode == "patch_section":
        target = state.get("target_section") or ""
        if not target or state.get("_patch_done"):
            return {}
        return {"target_section": target}

    if mode == "chat_followup":
        queue = list(state.get("_chat_queue") or [])
        if not queue:
            # First entry — initialize queue from intent_plan.
            patches = (state.get("intent_plan") or {}).get("sections_to_patch") or []
            queue = list(patches)
        if not queue:
            # Nothing left to patch — explicitly clear target_section so
            # route_section_dispatcher falls through to the verifier.
            return {"_chat_queue": [], "target_section": ""}
        head = queue.pop(0)
        section = head.get("section", "") if isinstance(head, dict) else str(head)
        feedback = head.get("feedback", "") if isinstance(head, dict) else ""
        return {
            "_chat_queue": queue,
            "target_section": section,
            "feedback": feedback,
        }

    # generate
    refine_queue = list(state.get("_refine_queue") or [])
    if refine_queue:
        head = refine_queue.pop(0)
        return {
            "_refine_queue": refine_queue,
            "target_section": head,
        }
    next_section = _next_generate_section(state)
    if next_section is None:
        return {}
    return {"target_section": next_section}


def _next_generate_section(state: MelAgentState) -> str | None:
    mel_plan = state.get("mel_plan", {}) or {}
    for section in SECTION_ORDER:
        if section not in mel_plan:
            return section
    return None


def route_after_section_writer(state: MelAgentState) -> str:
    """After writing a section, decide: another section, or verifier?"""
    mode = state.get("mode", "generate")

    if mode == "patch_section":
        # Single section by definition — mark done so dispatcher routes us
        # to the verifier next.
        return "section_dispatcher"

    if mode == "chat_followup":
        chat_queue = state.get("_chat_queue") or []
        if chat_queue:
            return "section_dispatcher"
        return "verifier"

    # generate: keep dispatching until SECTION_ORDER is exhausted AND any
    # refine queue is drained.
    refine_queue = state.get("_refine_queue") or []
    if refine_queue:
        return "section_dispatcher"
    if _next_generate_section(state) is not None:
        return "section_dispatcher"
    return "verifier"


def patch_marker_node(state: MelAgentState) -> dict:
    """In patch_section mode, set _patch_done after the writer runs once."""
    if state.get("mode") == "patch_section":
        return {"_patch_done": True}
    return {}


# ---------------------------------------------------------------------------
# Finalize node
# ---------------------------------------------------------------------------

def finalize_node(state: MelAgentState) -> dict:
    mel_plan = dict(state.get("mel_plan", {}) or {})
    source_registry = list(state.get("source_registry", []) or [])
    extracted_data = state.get("extracted_data", {}) or {}

    # Final metadata stamp
    metadata = dict(mel_plan.get("metadata") or {})
    metadata.setdefault("program_name", state.get("program_info", {}).get("program_name", ""))
    metadata.setdefault("created_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    metadata["finalized_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    mel_plan["metadata"] = metadata

    kb_sources = [s for s in source_registry if s.get("kind") == "kb"]
    web_sources = [s for s in source_registry if s.get("kind") == "web"]

    events = [
        {
            "type": "sources",
            "kb": kb_sources,
            "web": web_sources,
        },
        {
            "type": "mel_plan",
            "mel_plan": mel_plan,
            "source_registry": source_registry,
            "extracted_data": extracted_data,
        },
    ]

    return {
        "mel_plan": mel_plan,
        "pending_events": events,
    }


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

_compiled = None


def build_mel_graph():
    g = StateGraph(MelAgentState)

    g.add_node("prepare", prepare_node)
    g.add_node("planner", planner_node)
    g.add_node("chat_planner", chat_planner_node)
    g.add_node("researcher", researcher_node)
    g.add_node("execute_tools", tool_executor_node)
    g.add_node("extractor", data_extractor_node)
    g.add_node("section_dispatcher", section_dispatcher_node)
    g.add_node("section_writer", section_writer_node)
    g.add_node("patch_marker", patch_marker_node)
    g.add_node("verifier", verifier_node)
    g.add_node("finalize", finalize_node)

    g.set_entry_point("prepare")

    g.add_conditional_edges("prepare", route_after_prepare, {
        "planner": "planner",
        "chat_planner": "chat_planner",
        "section_dispatcher": "section_dispatcher",
    })

    g.add_edge("planner", "researcher")
    g.add_conditional_edges("researcher", route_researcher, {
        "tools": "execute_tools",
        "extract": "extractor",
    })
    g.add_edge("execute_tools", "researcher")
    g.add_edge("extractor", "section_dispatcher")

    g.add_conditional_edges("chat_planner", route_after_chat_planner, {
        "section_dispatcher": "section_dispatcher",
        "finalize": "finalize",
    })

    g.add_conditional_edges("section_dispatcher", route_section_dispatcher, {
        "section_writer": "section_writer",
        "verifier": "verifier",
    })
    g.add_edge("section_writer", "patch_marker")
    g.add_conditional_edges("patch_marker", route_after_section_writer, {
        "section_dispatcher": "section_dispatcher",
        "verifier": "verifier",
    })

    g.add_conditional_edges("verifier", route_verifier, {
        "refine": "section_dispatcher",
        "finalize": "finalize",
    })

    g.add_edge("finalize", END)

    sys.stderr.write(
        f"[mel.graph] compiled (max_iterations={MAX_ITERATIONS}, "
        f"max_refinement_cycles={MAX_REFINEMENT_CYCLES})\n"
    )
    sys.stderr.flush()

    return g.compile()


def get_compiled_graph():
    global _compiled
    if _compiled is None:
        _compiled = build_mel_graph()
    return _compiled
