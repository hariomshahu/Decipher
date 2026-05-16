"""
State definition for the MEL Agent LangGraph pipeline.

Mirrors the shape of `decipher_agent/state.py` but is dedicated to MEL plan
generation: structured `program_info` input, sequential section-writer
output, and a verifier-driven refinement loop.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


def replace_value(existing, new):
    """Reducer that overwrites with the latest value."""
    return new


class ToolCallRecord(TypedDict, total=False):
    id: str
    tool_name: str
    tool_input: dict
    tool_output: str
    summary: str
    duration_ms: int


# ---------------------------------------------------------------------------
# Section ordering — sequential write order so each writer can read every
# earlier section from `state["mel_plan"]`. Order is intentional:
#
#   - program_overview / theory_of_change first (foundational scaffolding)
#   - logical_framework / indicators next (the core measurement spine)
#   - data_collection / evaluation_plan / data_management feed off indicators
#   - analysis_and_reporting / learning_and_adaptation depend on the above
#   - roles_and_responsibilities / budget close the operational loop
#   - risks_and_mitigation last (informed by everything else)
#   - executive_summary last-of-last (summarizes the finished plan)
# ---------------------------------------------------------------------------
SECTION_ORDER: list[str] = [
    "program_overview",
    "theory_of_change",
    "logical_framework",
    "indicators",
    "data_collection",
    "evaluation_plan",
    "data_management",
    "analysis_and_reporting",
    "learning_and_adaptation",
    "roles_and_responsibilities",
    "budget",
    "risks_and_mitigation",
    "executive_summary",
]


class MelAgentState(TypedDict, total=False):
    # --- Inputs (set once in prepare) ---
    program_info: Annotated[dict, replace_value]
    # "generate" | "patch_section" | "chat_followup"
    mode: Annotated[str, replace_value]
    # When mode != "generate", the prior plan is loaded into existing_plan
    # and merged into mel_plan so writers can read sibling sections.
    existing_plan: Annotated[dict, replace_value]
    # patch_section: which section to refine.
    target_section: Annotated[str, replace_value]
    # patch_section / chat_followup: free-form user feedback.
    feedback: Annotated[str, replace_value]
    # chat_followup: the user's latest message (full text).
    user_message: Annotated[str, replace_value]
    # Stable per-turn id used for logging / cache keys.
    turn_id: Annotated[str, replace_value]

    # --- Planner output ---
    # {sub_questions, kb_search_queries, web_search_topics, must_search_kb,
    #  must_search_web, sections_to_patch}
    intent_plan: Annotated[dict, replace_value]

    # --- Researcher / tools ---
    # ReAct conversation between planner-prompted agent and the tool executor.
    messages: Annotated[list[dict], operator.add]
    tool_calls_log: Annotated[list[ToolCallRecord], operator.add]
    iteration: Annotated[int, replace_value]
    # KB hybrid-search hits, deduped via `_stable_chunk_id`.
    kb_chunks: Annotated[list[dict], replace_value]
    # SearXNG web search hits ({title, url, snippet, source_engine, ...}).
    web_results: Annotated[list[dict], replace_value]

    # --- Extractor ---
    # {indicators: [...], data_collection_methods: [...],
    #  evaluation_approaches: [...], budget_figures: [...], baselines: [...]}
    extracted_data: Annotated[dict, replace_value]

    # --- Section writer ---
    # The MEL plan being assembled, written to one section at a time.
    mel_plan: Annotated[dict, replace_value]

    # --- Verifier ---
    # {verdict, sections_to_refine, issues}
    verification_report: Annotated[dict, replace_value]
    refinement_cycles: Annotated[int, replace_value]

    # --- Source registry (for citation rewriting + frontend display) ---
    # [{source_id: "kb-3" | "web-2", title, url, snippet, kind}]
    source_registry: Annotated[list[dict], replace_value]

    # --- Internal control flags used by the graph router ---
    # Section names the verifier asked the writer to redo.
    _refine_queue: Annotated[list[str], replace_value]
    # In chat_followup mode, the queue of {section, feedback} patches.
    _chat_queue: Annotated[list[dict], replace_value]
    # In patch_section mode, set after the single section has been written.
    _patch_done: Annotated[bool, replace_value]

    # --- SSE event queue (drained by stream.py after each node) ---
    pending_events: Annotated[list[dict], operator.add]
