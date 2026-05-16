"""
Verifier node — runs both deterministic checks and an LLM audit, merges the
results, and decides whether to refine specific sections (verdict='refine')
or finalize (verdict='pass').

Refinement is bounded: MAX_REFINEMENT_CYCLES total, after which we always
return verdict='pass' so users get a result.
"""

from __future__ import annotations

import re
import sys

from app.services.llm import call_nova_pro_structured
from app.services.mel_agent.prompts import (
    SYSTEM_PROMPT,
    build_verifier_prompt,
)
from app.services.mel_agent.schemas import VERIFIER_SCHEMA
from app.services.mel_agent.state import MelAgentState, SECTION_ORDER


MAX_REFINEMENT_CYCLES = 1

# When the verifier asks to refine a section, also queue its dependents so we
# don't end up with cross-section references that point at IDs the rewritten
# section no longer produces (e.g. dashboard_indicators referring to
# indicator_ids that disappeared when indicators got rewritten).
SECTION_DEPENDENTS: dict[str, list[str]] = {
    "indicators": ["analysis_and_reporting", "logical_framework"],
    "logical_framework": ["indicators"],
    "budget": ["executive_summary"],
    "evaluation_plan": ["executive_summary", "data_collection"],
}


def verifier_node(state: MelAgentState) -> dict:
    program_info = state.get("program_info", {}) or {}
    mel_plan = dict(state.get("mel_plan", {}) or {})
    source_registry = state.get("source_registry", []) or []
    cycles = int(state.get("refinement_cycles", 0) or 0)

    events: list[dict] = [{
        "type": "status",
        "message": "Verifying MEL plan completeness and consistency...",
    }]

    # Budget exhaustion -> pass
    if cycles >= MAX_REFINEMENT_CYCLES:
        events.append({
            "type": "status",
            "message": (
                f"Refinement budget reached ({MAX_REFINEMENT_CYCLES}); "
                "finalizing the plan."
            ),
        })
        return {
            "verification_report": {
                "verdict": "pass",
                "sections_to_refine": [],
                "issues": [],
                "summary": "Budget exhausted",
            },
            "_refine_queue": [],
            "pending_events": events,
        }

    deterministic_issues = _run_deterministic_checks(
        mel_plan,
        program_info,
        source_registry,
    )

    # On the very first verifier pass (cycles=0) we ALSO consult the LLM;
    # after that we trust only the deterministic checks. The LLM verifier is
    # somewhat noisy and re-running it on a refined plan can introduce
    # new flags that contradict the earlier pass.
    llm_report: dict = {
        "verdict": "pass",
        "sections_to_refine": [],
        "issues": [],
        "summary": "",
    }
    if cycles == 0:
        try:
            llm_report = call_nova_pro_structured(
                build_verifier_prompt(
                    program_info=program_info,
                    mel_plan=mel_plan,
                    source_registry=source_registry,
                    required_sections=SECTION_ORDER,
                ),
                json_schema=VERIFIER_SCHEMA,
                system_prompt=SYSTEM_PROMPT,
                max_tokens=900,
                temperature=0.1,
            )
        except Exception as e:
            sys.stderr.write(f"[mel.verifier] LLM audit failed: {e}\n")
            sys.stderr.flush()

    merged_issues = list(deterministic_issues) + list(llm_report.get("issues") or [])
    sections_to_refine = list(llm_report.get("sections_to_refine") or [])
    for issue in deterministic_issues:
        sec = issue.get("section")
        if sec and sec in SECTION_ORDER and sec not in sections_to_refine:
            sections_to_refine.append(sec)

    # Filter to known sections only.
    sections_to_refine = [s for s in sections_to_refine if s in SECTION_ORDER]

    # Expand to include cross-section dependents so the rewritten plan
    # stays internally consistent (e.g. if `indicators` is being refined,
    # `analysis_and_reporting.dashboard_indicators` and `logical_framework`
    # must be redone too).
    expanded: list[str] = list(sections_to_refine)
    for sec in list(sections_to_refine):
        for dep in SECTION_DEPENDENTS.get(sec, []):
            if dep in SECTION_ORDER and dep not in expanded:
                expanded.append(dep)
    sections_to_refine = expanded

    # Re-write the queue in SECTION_ORDER order so writers see prior
    # (untouched) sections before they touch their own dependents.
    section_index = {s: i for i, s in enumerate(SECTION_ORDER)}
    sections_to_refine.sort(key=lambda s: section_index.get(s, 999))

    # Refusing to refine more than half the plan at once: this is the
    # exact failure mode the previous run hit (cycle 2 flagging 13/13
    # sections). Better to just finalize.
    if len(sections_to_refine) > len(SECTION_ORDER) // 2:
        events.append({
            "type": "status",
            "message": (
                f"Verifier flagged {len(sections_to_refine)} sections — too "
                "many to safely refine; finalizing the plan as-is."
            ),
        })
        return {
            "verification_report": {
                "verdict": "pass",
                "sections_to_refine": [],
                "issues": merged_issues,
                "summary": "Skipped refinement: too many sections flagged.",
            },
            "_refine_queue": [],
            "pending_events": events,
        }

    if not sections_to_refine and not merged_issues:
        verdict = "pass"
    elif not sections_to_refine:
        # Issues exist but none mapped to sections — pass to avoid loop
        verdict = "pass"
    else:
        verdict = "refine"

    next_cycle = cycles + (1 if verdict == "refine" else 0)
    events.append({
        "type": "status",
        "message": (
            f"Verification: {verdict} ({len(merged_issues)} issue(s)"
            + (f", refining: {', '.join(sections_to_refine)}"
               if sections_to_refine else "")
            + ")."
        ),
    })

    out: dict = {
        "verification_report": {
            "verdict": verdict,
            "sections_to_refine": sections_to_refine,
            "issues": merged_issues,
            "summary": llm_report.get("summary", ""),
            "cycles_used": next_cycle,
        },
        "refinement_cycles": next_cycle,
        "pending_events": events,
    }
    if verdict == "refine":
        # Drop these section keys so the section-writer loop will rewrite
        # them on the next pass.
        new_plan = {
            k: v for k, v in mel_plan.items()
            if k not in sections_to_refine
        }
        out["mel_plan"] = new_plan
        out["_refine_queue"] = sections_to_refine
    else:
        out["_refine_queue"] = []
    return out


def route_verifier(state: MelAgentState) -> str:
    """Decide where to go after the verifier."""
    report = state.get("verification_report") or {}
    verdict = report.get("verdict", "pass")
    if verdict == "refine" and report.get("sections_to_refine"):
        return "refine"
    return "finalize"


# ---------------------------------------------------------------------------
# Deterministic checks
# ---------------------------------------------------------------------------

_VALID_SOURCE_RE = re.compile(r"^(kb|web)-\d+$")


def _run_deterministic_checks(
    mel_plan: dict,
    program_info: dict,
    source_registry: list[dict],
) -> list[dict]:
    issues: list[dict] = []
    valid_source_ids = {s.get("source_id") for s in source_registry if s.get("source_id")}

    # 1) Missing required sections (only flag the foundational ones; the
    #    optional executive_summary is checked separately so first-cycle
    #    plans don't get flagged for a section we always write last).
    required = {
        "program_overview", "theory_of_change", "logical_framework",
        "indicators", "data_collection", "evaluation_plan",
        "data_management", "analysis_and_reporting",
        "learning_and_adaptation", "roles_and_responsibilities",
        "budget", "risks_and_mitigation",
    }
    for section in required:
        val = mel_plan.get(section)
        if val is None or (isinstance(val, (list, dict, str)) and not val):
            issues.append({
                "section": section,
                "type": "missing_field",
                "description": f"Section '{section}' is missing or empty.",
            })

    # 2) Duplicate indicator names (case-insensitive).
    indicators = mel_plan.get("indicators") or []
    if isinstance(indicators, list):
        seen_names: dict[str, int] = {}
        for ind in indicators:
            if not isinstance(ind, dict):
                continue
            name = (ind.get("name") or "").strip().lower()
            if not name:
                continue
            seen_names[name] = seen_names.get(name, 0) + 1
        for name, count in seen_names.items():
            if count > 1:
                issues.append({
                    "section": "indicators",
                    "type": "duplicate_indicator",
                    "description": f"Indicator name '{name}' appears {count} times.",
                })

    # 3) Citation validity — every non-null *_source must exist in registry.
    bad_citations = _check_citations(mel_plan, valid_source_ids)
    for sec, citation in bad_citations:
        issues.append({
            "section": sec,
            "type": "invalid_citation",
            "description": (
                f"In '{sec}' a *_source value '{citation}' does not match any "
                "source_id in the registry."
            ),
        })

    # 4) Budget percentages should sum to 95-105.
    budget = mel_plan.get("budget") or {}
    if isinstance(budget, dict):
        breakdown = budget.get("breakdown") or []
        if isinstance(breakdown, list) and breakdown:
            total = 0.0
            for entry in breakdown:
                if isinstance(entry, dict):
                    pct = entry.get("percentage")
                    try:
                        total += float(pct or 0)
                    except (TypeError, ValueError):
                        pass
            if not (95.0 <= total <= 105.0):
                issues.append({
                    "section": "budget",
                    "type": "inconsistent",
                    "description": (
                        f"Budget breakdown percentages sum to {total:.1f}, "
                        "expected 95-105."
                    ),
                })

    # 5) At least one outcome indicator per program objective.
    objectives = program_info.get("objectives") or []
    if objectives and isinstance(indicators, list):
        outcome_count = sum(
            1 for ind in indicators
            if isinstance(ind, dict) and (ind.get("type") or "").lower() == "outcome"
        )
        if outcome_count < len(objectives):
            issues.append({
                "section": "indicators",
                "type": "coverage_gap",
                "description": (
                    f"{len(objectives)} program objective(s) but only "
                    f"{outcome_count} outcome-type indicator(s)."
                ),
            })

    # 6) Theory of change must include all three outcome horizons.
    toc = mel_plan.get("theory_of_change") or {}
    if isinstance(toc, dict):
        outcomes = toc.get("outcomes") or {}
        for horizon in ("short_term", "medium_term", "long_term"):
            v = outcomes.get(horizon) if isinstance(outcomes, dict) else None
            if not v:
                issues.append({
                    "section": "theory_of_change",
                    "type": "missing_field",
                    "description": f"theory_of_change.outcomes.{horizon} is empty.",
                })

    # 7) Evaluation plan must include all three eval blocks.
    evalp = mel_plan.get("evaluation_plan") or {}
    if isinstance(evalp, dict):
        for block in ("baseline_study", "midterm_evaluation", "final_evaluation"):
            v = evalp.get(block)
            if not v:
                issues.append({
                    "section": "evaluation_plan",
                    "type": "missing_field",
                    "description": f"evaluation_plan.{block} is missing.",
                })

    # 8) Dashboard indicators must reference real indicator_ids from the
    #    indicators section (otherwise the UI shows OUT-7 / OUT-8 etc. that
    #    don't exist anywhere in the plan).
    ar = mel_plan.get("analysis_and_reporting") or {}
    if isinstance(ar, dict) and isinstance(indicators, list):
        valid_ids = {
            (ind.get("indicator_id") or "").strip()
            for ind in indicators
            if isinstance(ind, dict) and (ind.get("indicator_id") or "").strip()
        }
        valid_ids.discard("")
        for entry in ar.get("dashboard_indicators") or []:
            ind_id = (entry or "").strip()
            if ind_id and ind_id not in valid_ids:
                issues.append({
                    "section": "analysis_and_reporting",
                    "type": "inconsistent",
                    "description": (
                        f"dashboard_indicators references '{ind_id}' but no "
                        f"indicator with that indicator_id exists. Valid ids: "
                        f"{sorted(valid_ids) or '(none)'}."
                    ),
                })

    return issues


_SOURCE_FIELDS = (
    "baseline_source", "target_source", "method_source",
    "indicator_source", "amount_source", "budget_source",
    "methodology_source", "timeline_source",
)


def _check_citations(
    obj,
    valid: set[str],
    section_hint: str | None = None,
    out: list | None = None,
) -> list[tuple[str, str]]:
    """Walk the plan dict; collect (section, bad_source_id) for any
    *_source field that isn't null, isn't empty, and isn't in `valid`."""
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            new_hint = section_hint
            if section_hint is None and k in (
                "program_overview", "theory_of_change", "logical_framework",
                "indicators", "data_collection", "evaluation_plan",
                "data_management", "analysis_and_reporting",
                "learning_and_adaptation", "roles_and_responsibilities",
                "budget", "risks_and_mitigation", "executive_summary",
            ):
                new_hint = k
            if k in _SOURCE_FIELDS and v not in (None, "", "null"):
                if isinstance(v, str) and not _VALID_SOURCE_RE.match(v):
                    out.append((section_hint or "(plan)", v))
                elif isinstance(v, str) and v not in valid:
                    out.append((section_hint or "(plan)", v))
            else:
                _check_citations(v, valid, new_hint, out)
    elif isinstance(obj, list):
        for item in obj:
            _check_citations(item, valid, section_hint, out)
    return out
