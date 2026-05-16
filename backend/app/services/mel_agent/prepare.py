"""
Prepare node — normalizes program_info, hydrates state for the requested
mode (`generate` | `patch_section` | `chat_followup`), and emits the
opening status event.
"""

from __future__ import annotations

import uuid

from app.services.mel_agent.state import MelAgentState


def prepare_node(state: MelAgentState) -> dict:
    program_info = _normalize_program_info(state.get("program_info") or {})
    mode = (state.get("mode") or "generate").strip()
    if mode not in ("generate", "patch_section", "chat_followup"):
        mode = "generate"

    existing_plan = dict(state.get("existing_plan") or {})
    feedback = (state.get("feedback") or "").strip()
    user_message = (state.get("user_message") or "").strip()
    target_section = (state.get("target_section") or "").strip()
    turn_id = state.get("turn_id") or uuid.uuid4().hex

    name = program_info.get("program_name") or "this program"

    if mode == "generate":
        opening = (
            f"Starting MEL plan generation for '{name}'. "
            "I'll plan, research the knowledge base + open web, "
            "extract real indicators, then write each section."
        )
    elif mode == "patch_section":
        opening = (
            f"Regenerating section '{target_section or '?'}' "
            f"for '{name}' based on your feedback."
        )
    else:
        opening = f"Reading your follow-up about '{name}'..."

    events = [{"type": "status", "message": opening}]

    base = {
        "program_info": program_info,
        "mode": mode,
        "existing_plan": existing_plan,
        "target_section": target_section,
        "feedback": feedback,
        "user_message": user_message,
        "turn_id": turn_id,
        "iteration": 0,
        "messages": [],
        "kb_chunks": [],
        "web_results": [],
        "extracted_data": {},
        "verification_report": {},
        "refinement_cycles": 0,
        "intent_plan": {},
        "pending_events": events,
    }

    if mode == "generate":
        base["mel_plan"] = {}
        base["source_registry"] = []
    else:
        # Patch / followup: seed mel_plan with existing plan so writers can
        # read sibling sections, and preserve the prior source registry so
        # citations resolve consistently.
        base["mel_plan"] = dict(existing_plan)
        base["source_registry"] = list(
            (existing_plan.get("_source_registry") or []) if isinstance(existing_plan, dict) else []
        )
        # extracted_data is preserved if the prior plan stashed it; else
        # the patch path will skip extraction.
        base["extracted_data"] = dict(
            (existing_plan.get("_extracted_data") or {}) if isinstance(existing_plan, dict) else {}
        )

    return base


def _normalize_program_info(info: dict) -> dict:
    """Coerce list fields to lists, strings to stripped strings."""
    out: dict = {}
    out["program_name"] = (info.get("program_name") or "").strip()
    out["description"] = (info.get("description") or "").strip()
    out["duration"] = (info.get("duration") or "").strip()
    out["location"] = (info.get("location") or "").strip()
    out["target_beneficiaries"] = (info.get("target_beneficiaries") or "").strip()
    out["budget"] = (info.get("budget") or "").strip()

    for key in ("objectives", "sectors", "organizations"):
        raw = info.get(key) or []
        if isinstance(raw, str):
            raw = [raw]
        out[key] = [str(item).strip() for item in raw if str(item).strip()]
    return out
