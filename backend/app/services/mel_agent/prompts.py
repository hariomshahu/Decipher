"""
Prompt templates for the MEL Agent — system prompt, planner prompt, per-section
writer prompts, verifier prompt, and chat-followup planner prompt.

Each prompt is a small builder function so callers can interpolate program
context, prior sections, and source snippets without f-string bookkeeping
in the node code.
"""

from __future__ import annotations

import json
from typing import Any


SYSTEM_PROMPT = (
    "You are an expert MEL (Monitoring, Evaluation, and Learning) consultant "
    "with 15+ years of experience designing MEL plans for international "
    "development programs. You follow USAID, UN, and World Bank standards. "
    "You produce practical, comprehensive, and actionable MEL plans grounded "
    "in real-world examples from similar programs and cited evidence. You "
    "always cite sources using the supplied source_id strings (e.g. 'kb-3' "
    "for knowledge-base sources, 'web-2' for web sources)."
)


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------

PLANNER_PROMPT_TEMPLATE = """You are planning a research pass for a Monitoring, Evaluation and Learning (MEL) plan.

PROGRAM INFORMATION:
{program_info_block}

Your job is to decide:
1. Which sub-questions a researcher needs to answer to write a strong MEL plan for THIS program.
2. Which Pinecone knowledge-base queries to run (the KB contains thousands of USAID program documents and prior MEL plans).
3. Which open-web search topics to run via SearXNG (typical: sector benchmarks, country indicator standards, USAID/UN/WB framework references, recent evaluation methodology in this sector).

Return ONLY a JSON object matching this schema:
{{
  "sub_questions": ["What baseline maternal-mortality rates are typical in rural Kenya?", ...],
  "kb_search_queries": ["Maternal health Kenya MEL plan", "Capacity building community health workers indicators", ...],
  "web_search_topics": [
    {{"query": "USAID standard indicators maternal health", "category": "general"}},
    {{"query": "WHO maternal mortality reduction targets sub-saharan africa", "category": "science"}}
  ],
  "must_search_kb": true,
  "must_search_web": true
}}

Guidelines:
- 3 to 6 sub-questions, each tightly scoped.
- 2 to 4 KB queries, each phrased like a researcher would (program name + sector + location variants are usually best).
- 2 to 4 web topics. Use category "science" for academic / evaluation methodology, "news" for recent policy updates, "general" otherwise.
- must_search_kb / must_search_web are usually both true; only set false if obviously irrelevant for this program.
"""


def build_planner_prompt(program_info: dict) -> str:
    return PLANNER_PROMPT_TEMPLATE.format(
        program_info_block=_format_program_info(program_info),
    )


# ---------------------------------------------------------------------------
# Researcher (ReAct loop)
# ---------------------------------------------------------------------------

RESEARCHER_SYSTEM_PROMPT = (
    "You are a research planner for a MEL plan. You have access to four tools "
    "(knowledge_base_search, web_search, web_page_read, evidence_extractor). "
    "Your job is to call those tools enough times to cover every sub-question "
    "the planner identified, then signal that research is complete by emitting "
    '{"action": "done"}. '
    "Never write the MEL plan yourself — a downstream writer node handles that. "
    "Be efficient: 4 to 8 well-targeted tool calls is plenty; do not loop "
    "beyond that. After each tool call, decide whether more evidence is "
    "needed or whether you can hand off to the writer."
)


RESEARCHER_PROMPT_TEMPLATE = """You are researching evidence for a MEL plan.

PROGRAM INFORMATION:
{program_info_block}

PLANNER OUTPUT:
sub_questions:
{sub_questions}

kb_search_queries (run via knowledge_base_search):
{kb_queries}

web_search_topics (run via web_search):
{web_topics}

ITERATION HISTORY (most recent last):
{history_block}

COVERAGE SO FAR:
- Knowledge-base hits: {kb_count}
- Web search hits:     {web_count}
- Tool calls used:     {tool_count} of {max_iterations}

Your next action MUST be a JSON object — choose ONE of:

A) Call one or more tools (preferred while research is incomplete):
{{
  "action": "tools",
  "tool_calls": [
    {{"tool_name": "knowledge_base_search", "tool_input": {{"query": "..."}}}},
    {{"tool_name": "web_search", "tool_input": {{"query": "...", "category": "general|science|news"}}}},
    {{"tool_name": "web_page_read", "tool_input": {{"url": "https://...", "focus": "what to look for"}}}},
    {{"tool_name": "evidence_extractor", "tool_input": {{"text": "...", "research_question": "..."}}}}
  ]
}}

B) Hand off to the writer when coverage is sufficient:
{{"action": "done"}}

Guidelines:
- On the first turn, run BOTH knowledge_base_search (one or two of the planner's queries) AND web_search (one or two of the planner's topics) in a single tool_calls array — they execute in parallel.
- Only call web_page_read when a specific result URL looks high-value (e.g. a WHO/USAID standards page).
- Only call evidence_extractor on long pages where you need structured indicator/baseline extraction.
- Stop when you have at least one KB hit and one web hit, OR after {max_iterations} tool-call rounds — whichever comes first.
"""


def build_researcher_prompt(
    *,
    program_info: dict,
    intent_plan: dict,
    history: list[dict],
    kb_count: int,
    web_count: int,
    tool_count: int,
    max_iterations: int,
) -> str:
    sub_questions = "\n".join(
        f"  - {q}" for q in intent_plan.get("sub_questions", [])
    ) or "  (none)"
    kb_queries = "\n".join(
        f"  - {q}" for q in intent_plan.get("kb_search_queries", [])
    ) or "  (none)"
    web_topics_raw = intent_plan.get("web_search_topics", [])
    web_topics = "\n".join(
        f"  - {t.get('query', '')}  [category={t.get('category', 'general')}]"
        for t in web_topics_raw
    ) or "  (none)"

    history_lines: list[str] = []
    for entry in history[-12:]:
        if entry.get("role") == "agent_action":
            calls = entry.get("tool_calls", [])
            for c in calls:
                history_lines.append(
                    f"  CALL {c.get('tool_name', '?')}({_short_json(c.get('tool_input', {}))})"
                )
        elif entry.get("role") == "tool_result":
            history_lines.append(
                f"  RESULT {entry.get('tool_name', '?')}: {entry.get('summary', '')[:160]}"
            )
    history_block = "\n".join(history_lines) or "  (no prior calls)"

    return RESEARCHER_PROMPT_TEMPLATE.format(
        program_info_block=_format_program_info(program_info),
        sub_questions=sub_questions,
        kb_queries=kb_queries,
        web_topics=web_topics,
        history_block=history_block,
        kb_count=kb_count,
        web_count=web_count,
        tool_count=tool_count,
        max_iterations=max_iterations,
    )


# ---------------------------------------------------------------------------
# Section writers — one builder per MEL section
# ---------------------------------------------------------------------------

CITATION_RULES = (
    "CITATION RULES:\n"
    "- Whenever you use a value drawn from a source, populate the matching "
    "`*_source` field (e.g. baseline_source, target_source, method_source, "
    "amount_source) with the source_id (e.g. 'kb-3', 'web-2').\n"
    "- If a value is your own estimate (not from a source), set the "
    "matching `*_source` field to null.\n"
    "- Never invent source_ids — only use ones listed in the SOURCES block.\n"
    "- CRITICAL: NEVER write 'source_id: kb-3', '*_source=kb-3', "
    "'(Source: kb-3)', or any similar text inside other fields (system, "
    "storage, description, mitigation_strategy, purpose, etc.). Citations "
    "ONLY belong in dedicated `*_source` fields. Plain text fields must "
    "contain natural prose only — no inline citation markers of any kind.\n"
)


def _format_program_info(program_info: dict) -> str:
    fields = [
        ("Program Name", program_info.get("program_name", "")),
        ("Description", program_info.get("description", "")),
        ("Objectives", _join_list(program_info.get("objectives", []))),
        ("Duration", program_info.get("duration", "")),
        ("Location", program_info.get("location", "")),
        ("Target Beneficiaries", program_info.get("target_beneficiaries", "")),
        ("Budget", program_info.get("budget", "")),
        ("Sectors", _join_list(program_info.get("sectors", []))),
        ("Implementing Organizations", _join_list(program_info.get("organizations", []))),
    ]
    lines = [f"- {label}: {value or 'Not specified'}" for label, value in fields]
    return "\n".join(lines)


def _join_list(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v) or ""
    return str(value or "")


def _short_json(obj: Any, limit: int = 120) -> str:
    try:
        s = json.dumps(obj, ensure_ascii=False)
    except (TypeError, ValueError):
        s = str(obj)
    if len(s) > limit:
        s = s[: limit - 3] + "..."
    return s


def _format_sources_block(source_registry: list[dict], limit: int = 30) -> str:
    if not source_registry:
        return "(no sources retrieved — write from MEL best practices and mark every *_source as null)"
    lines = []
    for src in source_registry[:limit]:
        kind = src.get("kind", "?")
        sid = src.get("source_id", "?")
        title = (src.get("title") or "Untitled").strip()[:140]
        url = src.get("url") or ""
        snippet = (src.get("snippet") or "").strip()[:280].replace("\n", " ")
        lines.append(f"[{sid}] ({kind}) {title}")
        if url:
            lines.append(f"      url: {url}")
        if snippet:
            lines.append(f"      excerpt: {snippet}")
    return "\n".join(lines)


def _format_extracted_data(extracted: dict, limit_per_kind: int = 10) -> str:
    if not extracted:
        return "(none extracted)"
    parts: list[str] = []
    for kind in ("indicators", "baselines", "data_collection_methods", "evaluation_approaches", "budget_figures"):
        items = extracted.get(kind) or []
        if not items:
            continue
        parts.append(f"\n  {kind.upper()}:")
        for item in items[:limit_per_kind]:
            parts.append(f"    - {_short_json(item, 200)}")
    return "\n".join(parts) or "(none extracted)"


def _format_prior_sections(mel_plan: dict, exclude: str | None = None) -> str:
    if not mel_plan:
        return "(none — this is the first section)"
    parts: list[str] = []
    for key, val in mel_plan.items():
        if key == exclude or key == "metadata":
            continue
        parts.append(f"\n  {key.upper()}:")
        parts.append("    " + _short_json(val, 600))
    return "\n".join(parts) or "(none — this is the first section)"


def build_section_prompt(
    *,
    section_name: str,
    program_info: dict,
    extracted_data: dict,
    source_registry: list[dict],
    mel_plan: dict,
    feedback: str | None = None,
) -> str:
    section_directive = SECTION_DIRECTIVES.get(section_name, "")
    feedback_block = ""
    if feedback:
        feedback_block = (
            f"\n\nUSER FEEDBACK FOR THIS REGENERATION:\n{feedback.strip()[:1500]}\n"
            "Address every item of feedback above in your output."
        )
    return f"""Write the **{section_name}** section of a MEL plan for the following program.

PROGRAM INFORMATION:
{_format_program_info(program_info)}

PRIOR SECTIONS ALREADY WRITTEN (use them for cross-section consistency — do NOT contradict them):
{_format_prior_sections(mel_plan, exclude=section_name)}

EXTRACTED DATA FROM SOURCES (indicators, baselines, methods etc. that real similar programs used):
{_format_extracted_data(extracted_data)}

SOURCES (cite with source_id):
{_format_sources_block(source_registry)}

SECTION DIRECTIVE:
{section_directive}

{CITATION_RULES}{feedback_block}

Return ONLY the JSON object for this section that matches the supplied schema. Do not wrap it in markdown."""


# ---------------------------------------------------------------------------
# Per-section directives — distilled from the monolithic prompt in
# backend/mel_agent_api.py:184-423.
# ---------------------------------------------------------------------------

SECTION_DIRECTIVES: dict[str, str] = {
    "program_overview": (
        "Restate the program with a polished, structured summary. Pull "
        "objectives directly from program info; if 'key_stakeholders' is "
        "missing from the input, infer 4-7 plausible stakeholders from the "
        "sector and implementing organizations."
    ),
    "theory_of_change": (
        "Build a concrete theory of change with inputs, activities, outputs, "
        "short-term/medium-term/long-term outcomes, and final impact. Each "
        "list should have 3-7 items. The narrative `description` should be "
        "1-2 paragraphs explaining the causal pathway."
    ),
    "logical_framework": (
        "Goal first (one sentence), then 2-4 outcomes. For EACH outcome list "
        "2-4 indicators with name, description, baseline, target, data source, "
        "collection method, frequency, responsibility, and 2-4 assumptions. "
        "Indicators here can overlap with the standalone `indicators` "
        "section below — that's expected."
    ),
    "indicators": (
        "Produce 6-12 SMART indicators across output, outcome, and impact "
        "types. Each indicator MUST have indicator_id (e.g. OUT-1, OC-2, "
        "IMP-1), name, description, type, unit, baseline, baseline_source, "
        "targets (list of {period, target_value, target_source}), "
        "data_source, collection_method, method_source, frequency, "
        "responsible_party, disaggregation list, indicator_source.\n"
        "  USE EXTRACTED DATA AGGRESSIVELY: when EXTRACTED DATA above lists "
        "an indicator whose `name`/`baseline`/`target` match (or are close "
        "to) what this program needs, COPY THE EXACT BASELINE AND TARGET "
        "STRINGS into the corresponding fields and set baseline_source / "
        "target_source to the source_id from that extracted entry. Only fall "
        "back to a written baseline ('To be established during baseline "
        "study') when no extracted indicator covers that metric — do NOT "
        "write 'Not specified' if a real number is available in EXTRACTED "
        "DATA or in any source snippet. Prefer numeric baselines over vague "
        "placeholders wherever possible."
    ),
    "data_collection": (
        "List 3-6 collection methods (surveys, KIIs, FGDs, admin records, "
        "etc.) with description, indicators_measured, frequency, tools, and "
        "responsibility. Add a data_quality_assurance block with checks, "
        "validation_process, storage. Add a 6-12 row timeline of activities "
        "by month."
    ),
    "evaluation_plan": (
        "Provide baseline_study, midterm_evaluation, and final_evaluation "
        "(each with purpose, methodology, methodology_source, timeline, "
        "timeline_source, responsible_party). Add 2-4 learning_studies on "
        "topics specific to this program (each with topic, purpose, "
        "methodology, timeline)."
    ),
    "data_management": (
        "Concrete details for system (e.g. KoboToolbox / DHIS2 / Power BI), "
        "storage, security, access_control, backup, data_retention. Tailor "
        "to the program's likely tech maturity."
    ),
    "analysis_and_reporting": (
        "Set analysis_frequency, then list 3-5 reporting_schedule entries "
        "(report_type, frequency, audience, format, responsibility) and a "
        "list of 5-8 dashboard_indicators (use the indicator_ids you "
        "produced earlier)."
    ),
    "learning_and_adaptation": (
        "List 3-5 learning_questions, 3-5 adaptation_mechanisms, a "
        "reflection_sessions object (frequency, participants, process), and "
        "3-4 feedback_loops."
    ),
    "roles_and_responsibilities": (
        "List 4-7 roles (M&E Manager, Data Officer, etc.) with organization "
        "and 3-5 specific responsibilities each. Pull organization names "
        "from program_info.organizations where applicable."
    ),
    "budget": (
        "Provide total_mel_budget (string, ideally tied to program_info.budget "
        "if given — typically 5-10%% of total program budget) with "
        "budget_source, and a breakdown of 5-8 line items (activity, amount, "
        "amount_source, percentage). Percentages MUST sum to ~100."
    ),
    "risks_and_mitigation": (
        "List 4-7 risks (each with risk, impact, probability, "
        "mitigation_strategy). Cover at least: data quality, security, "
        "stakeholder engagement, political/contextual, and resource risks."
    ),
    "executive_summary": (
        "2-3 short paragraphs summarizing the WHOLE plan. Reference the "
        "goal from logical_framework, the number of indicators, the "
        "evaluation cadence, and the total MEL budget. This runs LAST so "
        "every prior section is available."
    ),
}


# ---------------------------------------------------------------------------
# Verifier
# ---------------------------------------------------------------------------

VERIFIER_PROMPT_TEMPLATE = """Audit this MEL plan for completeness and consistency.

PROGRAM INFORMATION:
{program_info_block}

GENERATED PLAN (JSON):
{plan_json}

SOURCE REGISTRY (only these source_ids are valid):
{source_ids}

Return ONLY a JSON object with this exact shape:
{{
  "verdict": "pass" | "refine",
  "sections_to_refine": ["indicators", "budget", ...],
  "issues": [
    {{"section": "indicators", "type": "duplicate_indicator|missing_field|invalid_citation|inconsistent|coverage_gap", "description": "..."}}
  ],
  "summary": "one short sentence"
}}

VERIFICATION CHECKLIST:
1. Every section in {required_sections} is present and non-empty.
2. No two indicators share the same `name` (case-insensitive).
3. Every `*_source` value (when not null) appears in the SOURCE REGISTRY.
4. budget.breakdown[].percentage values sum to 95-105.
5. At least one outcome indicator exists per program objective.
6. evaluation_plan has all three of baseline_study, midterm_evaluation, final_evaluation.
7. theory_of_change.outcomes covers short_term, medium_term, long_term.

If any check fails, set verdict="refine" and list the affected sections in `sections_to_refine`. Otherwise verdict="pass" with empty issues."""


def build_verifier_prompt(
    *,
    program_info: dict,
    mel_plan: dict,
    source_registry: list[dict],
    required_sections: list[str],
) -> str:
    plan_json = json.dumps(_strip_for_verifier(mel_plan), ensure_ascii=False, indent=2)
    if len(plan_json) > 24000:
        plan_json = plan_json[:24000] + "\n... (truncated for verifier)"
    source_ids = ", ".join(s.get("source_id", "?") for s in source_registry) or "(none)"
    return VERIFIER_PROMPT_TEMPLATE.format(
        program_info_block=_format_program_info(program_info),
        plan_json=plan_json,
        source_ids=source_ids,
        required_sections=json.dumps(required_sections),
    )


def _strip_for_verifier(plan: dict) -> dict:
    """Drop very long fields (raw chunks etc.) to keep verifier prompt small."""
    return {k: v for k, v in plan.items() if k != "metadata"}


# ---------------------------------------------------------------------------
# Chat-followup planner — interprets a free-form user message into one or
# more `patch_section` operations.
# ---------------------------------------------------------------------------

CHAT_PLANNER_PROMPT_TEMPLATE = """The user is iterating on an existing MEL plan via free-form chat.

PROGRAM INFORMATION:
{program_info_block}

EXISTING PLAN — section keys present: {section_keys}

USER MESSAGE:
{user_message}

Decide which sections need to be regenerated to satisfy the user's request, and rephrase the user's intent as concrete feedback for each section writer.

Return ONLY a JSON object:
{{
  "sections_to_patch": [
    {{"section": "indicators", "feedback": "Add disability disaggregation to all outcome indicators"}}
  ],
  "summary": "one short sentence describing what you'll change"
}}

Rules:
- Use ONLY these section names: {valid_sections}.
- Aim for 1-3 sections; never patch more than 4 in one go.
- If the user's message is ambiguous, pick the single most likely section and capture the ambiguity in `feedback`.
"""


def build_chat_planner_prompt(
    *,
    program_info: dict,
    existing_plan: dict,
    user_message: str,
    valid_sections: list[str],
) -> str:
    section_keys = ", ".join(sorted([k for k in existing_plan.keys() if k != "metadata"])) or "(empty)"
    return CHAT_PLANNER_PROMPT_TEMPLATE.format(
        program_info_block=_format_program_info(program_info),
        section_keys=section_keys,
        user_message=user_message.strip()[:1500],
        valid_sections=json.dumps(valid_sections),
    )


# ---------------------------------------------------------------------------
# Data extractor (per-source)
# ---------------------------------------------------------------------------

EXTRACTOR_PROMPT_TEMPLATE = """Extract concrete MEL-relevant data points from this source for a program in the following context.

PROGRAM CONTEXT:
{program_info_block}

SOURCE (source_id={source_id}):
title: {title}
{body}

Return ONLY a JSON object matching the supplied schema. If a category has no data in this source, return an empty list for it. Be conservative — never invent numbers; quote them verbatim from the source text."""


def build_extractor_prompt(
    *,
    program_info: dict,
    source_id: str,
    title: str,
    body: str,
) -> str:
    body = (body or "").strip()
    if len(body) > 12_000:
        body = body[:12_000] + "\n... (truncated)"
    return EXTRACTOR_PROMPT_TEMPLATE.format(
        program_info_block=_format_program_info(program_info),
        source_id=source_id,
        title=(title or "Untitled")[:200],
        body=body,
    )
