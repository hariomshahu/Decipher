"""
Planner node — turns `program_info` into a research plan
(sub-questions + KB queries + web search topics) using a single Nova call
with a strict JSON schema.

For non-`generate` modes (`patch_section`, `chat_followup`) we skip the
planner: the patch / followup nodes synthesize a much smaller intent_plan
inline.
"""

from __future__ import annotations

import sys

from app.services.llm import call_nova_pro_structured
from app.services.mel_agent.prompts import (
    SYSTEM_PROMPT,
    build_planner_prompt,
    build_chat_planner_prompt,
)
from app.services.mel_agent.schemas import PLANNER_SCHEMA, CHAT_PLANNER_SCHEMA
from app.services.mel_agent.state import MelAgentState, SECTION_ORDER


def planner_node(state: MelAgentState) -> dict:
    """Build the research plan for the `generate` mode."""
    program_info = state.get("program_info", {}) or {}
    events: list[dict] = [
        {"type": "status", "message": "Planning research strategy for the MEL plan..."}
    ]

    fallback = _build_fallback_plan(program_info)

    try:
        plan = call_nova_pro_structured(
            build_planner_prompt(program_info),
            json_schema=PLANNER_SCHEMA,
            system_prompt=SYSTEM_PROMPT,
            max_tokens=1200,
            temperature=0.2,
        )
    except Exception as e:
        sys.stderr.write(f"[mel.planner] Nova call failed, using fallback: {e}\n")
        sys.stderr.flush()
        plan = fallback
    else:
        plan = _coerce_plan(plan, fallback)

    sub_q = len(plan.get("sub_questions", []))
    kb_q = len(plan.get("kb_search_queries", []))
    web_t = len(plan.get("web_search_topics", []))
    events.append({
        "type": "status",
        "message": (
            f"Plan ready: {sub_q} sub-question(s), {kb_q} KB query/queries, "
            f"{web_t} web topic(s)."
        ),
    })

    return {
        "intent_plan": plan,
        "iteration": 0,
        "messages": [],
        "kb_chunks": [],
        "web_results": [],
        "extracted_data": {},
        "mel_plan": {},
        "source_registry": [],
        "verification_report": {},
        "refinement_cycles": 0,
        "pending_events": events,
    }


def chat_planner_node(state: MelAgentState) -> dict:
    """For mode=chat_followup: read the user message, decide which sections
    to patch and what feedback to pass into each one."""
    program_info = state.get("program_info", {}) or {}
    existing_plan = state.get("existing_plan", {}) or {}
    user_message = state.get("user_message", "") or state.get("feedback", "") or ""
    events: list[dict] = [
        {"type": "status", "message": "Interpreting your follow-up..."}
    ]

    if not user_message.strip():
        events.append({
            "type": "status",
            "message": "No follow-up message provided.",
        })
        return {
            "intent_plan": {"sections_to_patch": []},
            "pending_events": events,
        }

    try:
        plan = call_nova_pro_structured(
            build_chat_planner_prompt(
                program_info=program_info,
                existing_plan=existing_plan,
                user_message=user_message,
                valid_sections=SECTION_ORDER,
            ),
            json_schema=CHAT_PLANNER_SCHEMA,
            system_prompt=SYSTEM_PROMPT,
            max_tokens=600,
            temperature=0.2,
        )
    except Exception as e:
        sys.stderr.write(f"[mel.chat_planner] Nova call failed: {e}\n")
        sys.stderr.flush()
        plan = {"sections_to_patch": [], "summary": "Could not interpret the message."}

    valid = set(SECTION_ORDER)
    sections = []
    for entry in plan.get("sections_to_patch", []) or []:
        section = (entry.get("section") or "").strip()
        feedback = (entry.get("feedback") or "").strip()
        if section in valid and feedback:
            sections.append({"section": section, "feedback": feedback})
    sections = sections[:4]
    summary = plan.get("summary") or ""

    if sections:
        events.append({
            "type": "status",
            "message": (
                f"Will update {len(sections)} section(s): "
                + ", ".join(s["section"] for s in sections)
                + (f" — {summary}" if summary else "")
            ),
        })
    else:
        events.append({
            "type": "status",
            "message": "Could not map the follow-up to a section. Try rephrasing.",
        })

    return {
        "intent_plan": {"sections_to_patch": sections, "summary": summary},
        "mel_plan": dict(existing_plan),
        # source_registry preserved across the followup; load from existing
        # plan if it carried one.
        "source_registry": list(existing_plan.get("_source_registry", []) or []),
        "pending_events": events,
    }


# ---------------------------------------------------------------------------
# Fallback / coercion
# ---------------------------------------------------------------------------

def _coerce_plan(raw: dict, fallback: dict) -> dict:
    """Make sure required keys exist with sane defaults."""
    if not isinstance(raw, dict):
        return fallback
    plan: dict = {
        "sub_questions": [],
        "kb_search_queries": [],
        "web_search_topics": [],
        "must_search_kb": True,
        "must_search_web": True,
    }
    sub_q = raw.get("sub_questions") or fallback["sub_questions"]
    plan["sub_questions"] = [str(s).strip() for s in sub_q if str(s).strip()][:8]

    kb_q = raw.get("kb_search_queries") or fallback["kb_search_queries"]
    plan["kb_search_queries"] = [str(s).strip() for s in kb_q if str(s).strip()][:6]

    web_t_raw = raw.get("web_search_topics") or fallback["web_search_topics"]
    web_t: list[dict] = []
    for entry in web_t_raw:
        if isinstance(entry, dict):
            q = (entry.get("query") or "").strip()
            cat = (entry.get("category") or "general").strip()
            if cat not in ("general", "science", "news"):
                cat = "general"
            if q:
                web_t.append({"query": q, "category": cat})
        elif isinstance(entry, str) and entry.strip():
            web_t.append({"query": entry.strip(), "category": "general"})
    plan["web_search_topics"] = web_t[:6]

    plan["must_search_kb"] = bool(raw.get("must_search_kb", True))
    plan["must_search_web"] = bool(raw.get("must_search_web", True))

    if not plan["sub_questions"]:
        plan["sub_questions"] = fallback["sub_questions"]
    if not plan["kb_search_queries"]:
        plan["kb_search_queries"] = fallback["kb_search_queries"]
    if not plan["web_search_topics"]:
        plan["web_search_topics"] = fallback["web_search_topics"]
    return plan


def _build_fallback_plan(program_info: dict) -> dict:
    """Heuristic plan used when Nova fails — same shape the agent expects."""
    name = (program_info.get("program_name") or "").strip()
    sectors = [s for s in (program_info.get("sectors") or []) if s]
    location = (program_info.get("location") or "").strip()
    description = (program_info.get("description") or "").strip()
    organizations = [o for o in (program_info.get("organizations") or []) if o]

    sub_questions: list[str] = []
    if name:
        sub_questions.append(f"What outcomes did similar programs to '{name}' achieve?")
    if sectors:
        sub_questions.append(
            f"What are standard MEL indicators for the {', '.join(sectors)} sector(s)?"
        )
    if location:
        sub_questions.append(f"What baseline data exists for this work in {location}?")
    sub_questions.append("What evaluation methodology is appropriate for this program?")
    sub_questions.append("What MEL budget allocation is typical for similar programs?")

    kb_queries: list[str] = []
    parts = [name] + sectors + ([location] if location else [])
    primary = " ".join(p for p in parts if p)
    if primary:
        kb_queries.append(primary)
    if sectors:
        kb_queries.append(f"{' '.join(sectors)} MEL plan monitoring evaluation")
    if description:
        kb_queries.append(description[:200])
    if not kb_queries:
        kb_queries.append("monitoring evaluation learning plan")

    web_topics: list[dict] = []
    if sectors:
        web_topics.append({
            "query": f"USAID standard indicators {sectors[0]}",
            "category": "general",
        })
        web_topics.append({
            "query": f"{sectors[0]} program evaluation methodology benchmarks",
            "category": "science",
        })
    if location:
        web_topics.append({
            "query": f"{location} {' '.join(sectors[:1])} development indicators baseline",
            "category": "general",
        })
    if not web_topics:
        web_topics.append({
            "query": f"{name} monitoring evaluation",
            "category": "general",
        })

    return {
        "sub_questions": sub_questions[:6],
        "kb_search_queries": kb_queries[:4],
        "web_search_topics": web_topics[:4],
        "must_search_kb": True,
        "must_search_web": True,
    }
