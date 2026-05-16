"""
Section writer node — writes the MEL plan one section at a time, in
SECTION_ORDER. Each writer call sees:

  * `program_info`
  * the previously-written sections in `state["mel_plan"]` (consistency)
  * `extracted_data` (real indicators, baselines, methods from sources)
  * `source_registry` (so it can cite by source_id)

This same node is reused for `patch_section` and `chat_followup`: the graph
configures `state["target_section"]` (and optional `state["feedback"]`) and
runs only that section.
"""

from __future__ import annotations

import html
import re
import sys
import time
from datetime import datetime, timezone

from app.services.llm import call_nova_pro_structured
from app.services.mel_agent.prompts import (
    SYSTEM_PROMPT,
    build_section_prompt,
)
from app.services.mel_agent.schemas import (
    SECTION_SCHEMAS,
    SECTION_UNWRAP_KEYS,
)
from app.services.mel_agent.state import MelAgentState, SECTION_ORDER


# Per-section token caps — shorter sections need less budget.
_SECTION_TOKEN_CAPS: dict[str, int] = {
    "program_overview": 1200,
    "theory_of_change": 2000,
    "logical_framework": 3000,
    "indicators": 4000,
    "data_collection": 2400,
    "evaluation_plan": 2400,
    "data_management": 800,
    "analysis_and_reporting": 1500,
    "learning_and_adaptation": 1500,
    "roles_and_responsibilities": 1800,
    "budget": 1500,
    "risks_and_mitigation": 1800,
    "executive_summary": 800,
}


def section_writer_node(state: MelAgentState) -> dict:
    """Write a single section determined by `state["target_section"]`.

    For mode="generate" the graph driver sets target_section to the next
    section in SECTION_ORDER and re-enters this node until the loop ends
    (see graph.py route_after_section).
    """
    program_info = state.get("program_info", {}) or {}
    extracted_data = state.get("extracted_data", {}) or {}
    source_registry = state.get("source_registry", []) or []
    mel_plan = dict(state.get("mel_plan", {}) or {})
    section = (state.get("target_section") or "").strip()
    feedback = (state.get("feedback") or "").strip()
    mode = (state.get("mode") or "generate").strip()

    if section not in SECTION_SCHEMAS:
        return {
            "pending_events": [{
                "type": "status",
                "message": f"Unknown section '{section}', skipping.",
            }],
        }

    schema = SECTION_SCHEMAS[section]
    pretty = section.replace("_", " ")
    events: list[dict] = [{
        "type": "status",
        "message": f"Writing section: {pretty}...",
    }]

    prompt = build_section_prompt(
        section_name=section,
        program_info=program_info,
        extracted_data=extracted_data,
        source_registry=source_registry,
        mel_plan=mel_plan,
        feedback=feedback or None,
    )

    t0 = time.perf_counter()
    try:
        raw = call_nova_pro_structured(
            prompt,
            json_schema=schema,
            system_prompt=SYSTEM_PROMPT,
            max_tokens=_SECTION_TOKEN_CAPS.get(section, 2000),
            temperature=0.4 if mode == "generate" else 0.3,
        )
    except Exception as e:
        sys.stderr.write(
            f"[mel.section_writer] section={section} Nova call failed: {e}\n"
        )
        sys.stderr.flush()
        events.append({
            "type": "status",
            "message": f"Section '{pretty}' failed; keeping prior content if any.",
        })
        return {"pending_events": events}

    # Some sections wrap their payload in a sub-key (e.g. {"indicators": [...]}
    # for the indicators section). Unwrap so callers can read mel_plan["indicators"]
    # as a list directly.
    unwrap = SECTION_UNWRAP_KEYS.get(section)
    if unwrap and isinstance(raw, dict) and unwrap in raw:
        payload = raw[unwrap]
    else:
        payload = raw

    # Nova occasionally HTML-escapes apostrophes / quotes in structured output
    # (e.g. "&#x27;...&#x27;"). Also strip any inline `*_source='x'` /
    # `source_id: x` litter that the LLM stuffs into free-text fields when the
    # schema doesn't expose a *_source slot. Walk the payload once so every
    # downstream consumer sees clean text.
    payload = _sanitize_writer_output(payload)

    mel_plan[section] = payload

    # Stamp / refresh metadata
    metadata = dict(mel_plan.get("metadata") or {})
    metadata.setdefault("program_name", program_info.get("program_name", ""))
    metadata.setdefault("created_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    metadata["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    metadata["version"] = int(metadata.get("version", 0) or 0) + 1
    mel_plan["metadata"] = metadata

    duration_ms = int((time.perf_counter() - t0) * 1000)

    events.append({
        "type": "section_complete",
        "section_name": section,
        "content": payload,
        "duration_ms": duration_ms,
    })
    return {
        "mel_plan": mel_plan,
        "pending_events": events,
    }


# ---------------------------------------------------------------------------
# Loop driver — used by graph.py to step through sections sequentially in
# generate / refine mode without exploding the graph node count.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Output sanitization — clean up HTML escapes and inline citation litter
# that some Nova outputs include.
# ---------------------------------------------------------------------------

# Matches trailing patterns the LLM stuffs into free-text fields, e.g.
#   "system: KoboToolbox source_id: kb-3"
#   "...for Kenyans. *_source='kb-3, kb-4'"
#   "Methodology details. (Source: kb-2)"
_INLINE_CITATION_TAIL_RE = re.compile(
    r"""
    [\s,;.()\[\]'"]*           # leading punctuation / whitespace
    (?:
        \*?_?source(?:_id)?      # source / _source / *_source / source_id
        \s*[:=]\s*
        ['"]?[A-Za-z0-9_\-,\s]+?['"]?
      |
        \(?\s*[Ss]ource\s*[:=]\s*['"]?[A-Za-z0-9_\-,\s]+?['"]?\s*\)?
    )
    [\s.;,)]*$
    """,
    re.VERBOSE,
)


def _clean_string(s: str) -> str:
    if not isinstance(s, str):
        return s
    out = html.unescape(s)
    # Strip up to two trailing inline-citation tails ("...x. source_id: kb-3. *_source='kb-4'")
    for _ in range(2):
        new = _INLINE_CITATION_TAIL_RE.sub("", out).rstrip()
        if new == out:
            break
        out = new
    return out


def _sanitize_writer_output(obj):
    if isinstance(obj, str):
        return _clean_string(obj)
    if isinstance(obj, list):
        return [_sanitize_writer_output(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_writer_output(v) for k, v in obj.items()}
    return obj


def next_section_for_generate(state: MelAgentState) -> str | None:
    """Return the next section to write for mode='generate', or None when done.

    Skips sections already populated (so a refinement cycle can target only
    sections the verifier flagged).
    """
    mel_plan = state.get("mel_plan", {}) or {}
    sections_to_refine = state.get("_refine_queue") or []
    if sections_to_refine:
        return sections_to_refine[0]
    for section in SECTION_ORDER:
        if section not in mel_plan:
            return section
    return None
