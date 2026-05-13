"""
Writer node — Phase 3 of the role-based redesign.

Replaces `synthesize_node` (behind `DECIPHER_USE_NEW_WRITER`). Three paths:

  - `write_research`:      decompose -> map -> build_fact_registry -> draft
                           -> enrich, using the Planner's retrieval_plan
                           for section allocation and
                           conversation_memory.prior_answer_summary for
                           restatement suppression.
  - `write_concise`:       2-4 sentence path for realtime / simple_fact,
                           with an `answer_style` knob from the Planner.
  - `write_conversational`: short, memory-aware small-talk answer. The
                           Researcher bypasses this in most cases and
                           answers directly, but the writer handles it
                           on paths where synthesis is invoked with a
                           conversational query_type.

Output contract matches `synthesize_node`: writes `answer`, `sources`,
`mapped_sources`, `sub_questions`, and — new — `fact_registry` onto state.
"""

from __future__ import annotations

import hashlib
import json as _json_std
import os
import re
import sys
import threading as _threading
import time

from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.citation_validator import (
    validate_grounded_citations,
)
from app.services.decipher_agent.fact_registry import (
    build_fact_registry,
    format_registry_for_draft,
)
from app.services.decipher_agent.synthesis import (
    MAX_KB_DOCS,
    MAX_WEB_SOURCES,
    _emit_status,
    _strip_lead_label,
    _strip_empty_sections,
    _trim_citation_bombs,
    _cited_ids_in,
    assemble_final_sources,
    decompose_query,
    diversify_chunks,
    group_chunks_by_doc,
    rank_docs,
    prep_web_sources,
    run_map_stage,
    run_enrich_stage,
    _format_critic_feedback,
    _concise_synthesis,
)
from app.services.llm import (
    call_nova_pro,
    call_nova_pro_structured,
    structured_outputs_enabled,
)


DRAFT_MAX_TOKENS = 8000
DRAFT_FALLBACK_MAX_TOKENS = 6000


# ---------------------------------------------------------------------
# Draft cache for rewrite_only refinement cycles.
#
# Keyed on (turn_id, sha256(query + sub_questions + mapped + fact_registry
# + retrieval_plan + critic_feedback)). ``critic_feedback`` is included
# so a rewrite_only cycle with *new* feedback always recomputes: we only
# collapse when both the evidence base AND the critic's list of issues
# are bit-for-bit identical to a prior call. That protects answer
# quality on cycles where the refinement loop is actively converging,
# while still paying off on the common "loop detects same issues twice"
# case where the payoff is the full ~25-35 s Nova ``converse`` call.
#
# Strictly per-turn — the cache is dropped by ``clear_draft_cache(turn_id)``
# from ``stream.py``'s ``finally`` block so cross-turn stale drafts are
# impossible.
# ---------------------------------------------------------------------

_DRAFT_CACHE: dict[tuple[str, str], str] = {}
_DRAFT_CACHE_LOCK = _threading.Lock()


def _draft_input_hash(
    query: str,
    sub_questions: list[str],
    mapped: list[dict],
    fact_registry: list[dict],
    retrieval_plan: list[dict] | None,
    critic_feedback: str = "",
) -> str:
    """Stable hash of everything that should change the draft output."""
    fact_repr = [
        {
            "claim": (f.get("claim") or "").strip(),
            "supporting_ids": sorted(
                [str(x) for x in (f.get("supporting_ids") or [])]
            ),
            "confidence": f.get("confidence", ""),
        }
        for f in (fact_registry or [])
    ]
    mapped_repr = [
        {
            "source_id": m.get("source_id", ""),
            "s3_key": m.get("s3_key") or m.get("url") or "",
        }
        for m in (mapped or [])
    ]
    plan_repr = [
        {
            "sub_question": (r.get("sub_question") or "").strip(),
            "preferred_tools": sorted(r.get("preferred_tools") or []),
        }
        for r in (retrieval_plan or [])
    ]
    payload = _json_std.dumps(
        {
            "q": (query or "").strip(),
            "sq": [(s or "").strip() for s in (sub_questions or [])],
            "facts": fact_repr,
            "mapped": mapped_repr,
            "plan": plan_repr,
            # Normalize whitespace so trivial formatting differences in the
            # critic_feedback block don't defeat the cache.
            "fb": " ".join((critic_feedback or "").split()),
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _draft_cache_get(turn_id: str | None, key: str) -> str | None:
    if not turn_id:
        return None
    with _DRAFT_CACHE_LOCK:
        return _DRAFT_CACHE.get((turn_id, key))


def _draft_cache_put(turn_id: str | None, key: str, answer: str) -> None:
    if not turn_id or not answer:
        return
    with _DRAFT_CACHE_LOCK:
        _DRAFT_CACHE[(turn_id, key)] = answer


def clear_draft_cache(turn_id: str | None) -> None:
    """Drop cached draft(s) for a finished turn. Safe with ``None``."""
    if not turn_id:
        return
    with _DRAFT_CACHE_LOCK:
        for k in list(_DRAFT_CACHE.keys()):
            if k[0] == turn_id:
                del _DRAFT_CACHE[k]


def _writer_cache_enabled() -> bool:
    """``DECIPHER_WRITER_CACHE=0`` disables the rewrite_only draft cache
    without touching code. On by default."""
    return os.environ.get("DECIPHER_WRITER_CACHE", "1") != "0"


_HEADING_LINE_RE = re.compile(r"^(\s*)(#{1,6})\s*(.+?)\s*$")


def _normalize_heading(text: str) -> str:
    """Casefold + collapse whitespace + strip trailing punctuation so we can
    match plan headings against what the LLM emitted regardless of minor
    formatting differences."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    t = t.rstrip(":.,;")
    return t


def _strip_invalid_sections(answer: str, allowed_headings: list[str]) -> tuple[str, list[str]]:
    """Drop any `## <heading>` section whose heading is not in the allowed
    set (plus the sentinel `Bottom line`). Everything until the next
    heading is removed with it. Returns (new_answer, dropped_headings).
    """
    if not answer:
        return answer, []
    allowed = {_normalize_heading(h) for h in (allowed_headings or []) if h}
    allowed.add(_normalize_heading("Bottom line"))
    # Recommendation pivot: writer may emit either `## Bottom line` or
    # `## Next steps` as the closing section depending on the
    # planner's answer_style. Both are whitelisted unconditionally so
    # neither gets stripped here even when the model picks the other
    # variant for a given turn. The legacy verbose form
    # `## Recommended next steps for your context` is also accepted
    # so any in-flight or cached drafts from before the relabel
    # don't get filtered out.
    allowed.add(_normalize_heading("Next steps"))
    allowed.add(_normalize_heading("Recommended next steps for your context"))
    # Long-form Claude-style scaffolding (DECIPHER_LONG_FORM_RESEARCH).
    # Unconditionally whitelist the structural headings the writer
    # emits when answer_style is deep_research or recommendation.
    # Whitelisting them even when long-form is OFF is safe -- if the
    # model emits them on a non-long-form turn, the contents will
    # still be valid markdown; we just don't bias the model toward
    # them in the prompt. This keeps the validator from accidentally
    # stripping them on edge cases (e.g. a long-form rewrite_only
    # cycle where the prompt didn't repeat the whitelist). Both the
    # current short label `## Summary` and the legacy verbose
    # `## Executive summary` are accepted for cache-safety during
    # the relabel.
    allowed.add(_normalize_heading("Summary"))
    allowed.add(_normalize_heading("Executive summary"))
    allowed.add(_normalize_heading("Context and evidence base"))
    allowed.add(_normalize_heading("Limitations and caveats"))
    if not allowed:
        return answer, []

    out_lines: list[str] = []
    dropped: list[str] = []
    skipping = False
    for line in answer.split("\n"):
        m = _HEADING_LINE_RE.match(line)
        if m and len(m.group(2)) <= 3:
            hnorm = _normalize_heading(m.group(3))
            if hnorm in allowed:
                skipping = False
                out_lines.append(line)
                continue
            skipping = True
            dropped.append(m.group(3).strip())
            continue
        if not skipping:
            out_lines.append(line)

    cleaned = "\n".join(out_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip() + "\n"
    return cleaned, dropped


def _ensure_long_form_summary_heading(answer: str, intent_plan: dict) -> str:
    """Guarantee long-form answers open with a labeled ``## Summary`` block.

    Failure mode this guards against: when ``_run_long_form_extras_pass``
    fails (or the single-pass LLM forgets the heading), the answer renders
    with an unlabeled lead paragraph followed by ``## Context and evidence
    base``. The user-visible bug is "where did the summary go" — we asked
    for a Summary heading but rendered prose without one.

    Logic:
      1. If long-form is OFF (or intent_plan opts out), return as-is.
      2. If the answer already contains a ``## Summary`` (or the legacy
         ``## Executive summary``) heading anywhere in the first 500
         chars, return as-is.
      3. Otherwise: locate the leading prose paragraph (everything before
         the first ``## `` heading) and prepend ``## Summary\\n`` to it.
         If the answer starts with a ``## `` heading already (no leading
         prose), insert a placeholder Summary derived from the first
         topical section's lead is NOT done — we leave the answer
         unchanged in that pathological case rather than fabricating a
         summary.

    The legacy verbose ``## Executive summary`` heading is also rewritten
    to the canonical short form here, as a belt-and-suspenders safeguard
    on top of the extras-pass parser's normalization.
    """
    if not answer:
        return answer
    if not _is_long_form_style(intent_plan or {}):
        return answer

    # Belt-and-suspenders: rewrite a stray legacy heading to the short
    # form even if the extras-pass parser missed it (e.g. when the
    # single-pass LLM emitted `## Executive summary` despite the
    # explicit "do not use" instruction).
    if re.search(r"^\s*##\s*Executive summary\s*$", answer, flags=re.MULTILINE | re.IGNORECASE):
        answer = re.sub(
            r"^\s*##\s*Executive summary\s*$",
            "## Summary",
            answer,
            count=1,
            flags=re.MULTILINE | re.IGNORECASE,
        )

    # Already labeled — nothing to fix. Check the first ~500 chars so
    # we don't accidentally treat a `## Summary` deep inside the body
    # (unlikely, but defensive) as the lead summary.
    head = answer[:500]
    if re.search(r"(?im)^\s*##\s*Summary\s*$", head):
        return answer

    # Find the first `## ` heading line. Everything before it is the
    # leading prose.
    m = re.search(r"(?m)^\s*##\s+\S", answer)
    if not m:
        # No topical headings at all — answer is just prose. Leave it
        # alone; could be a clarify/conversational turn that took an
        # unexpected long-form path.
        return answer
    lead_prose = answer[:m.start()].strip()
    rest = answer[m.start():]
    if not lead_prose:
        # Answer starts with a heading already — no orphan prose to
        # wrap. Don't fabricate a summary; let the rest render as-is.
        return answer
    # Wrap the orphan prose with the canonical heading.
    return f"## Summary\n{lead_prose}\n\n{rest}"


# Matches clauses the LLM emits when a caveat field was empty in the fact
# registry, e.g. "... the setting is X. A caveat is that (none)." We strip
# the whole sentence so the bullet reads cleanly. Case-insensitive, tolerates
# minor wording variants like "(none noted)", "(none specified)", "(n/a)".
_EMPTY_CAVEAT_RE = re.compile(
    r"(?i)\s*(?:A|The)\s+caveat\s+is\s+that\s*\(\s*"
    r"(?:none|none\s+noted|none\s+specified|n/?a|not\s+applicable)\s*\)\s*\.?",
)


def _strip_empty_caveats(answer: str) -> tuple[str, int]:
    """Remove literal empty-caveat boilerplate from the answer.

    The draft LLM sometimes renders registry rows whose caveat field was
    blank as the literal string "A caveat is that (none)." -- leaks that
    should never appear in the final answer. Returns (clean_answer, count).
    """
    if not answer or "caveat" not in answer.lower():
        return answer, 0
    new_answer, n = _EMPTY_CAVEAT_RE.subn("", answer)
    if n:
        # Collapse any double spaces left by the substitution.
        new_answer = re.sub(r"[ \t]{2,}", " ", new_answer)
        # Collapse stranded ". ." or " ." artifacts.
        new_answer = re.sub(r"\s+\.", ".", new_answer)
    return new_answer, n


def _format_retrieval_plan_sections(
    retrieval_plan: list[dict] | None,
    sub_questions: list[str],
    fallback_title: str = "Key findings",
) -> tuple[list[str], list[str]]:
    """Choose the section headings for the draft.

    Prefers the planner's `retrieval_plan` sub_question list (one section
    per sub-question). Falls back to the decomposer-produced sub_questions
    when the planner didn't supply a plan. Always returns (headings,
    notes) where `notes` contains extra guidance for the prompt (e.g.
    style hints).
    """
    notes: list[str] = []
    headings: list[str] = []

    if retrieval_plan:
        for item in retrieval_plan:
            sq = (item.get("sub_question") or "").strip()
            if sq:
                headings.append(sq)
        if headings:
            notes.append(
                "Section headings come from the Planner's retrieval_plan — "
                "each one maps to a specific sub-question the user cares about."
            )
            return headings, notes

    for sq in sub_questions:
        sq = (sq or "").strip()
        if sq:
            headings.append(sq)

    if not headings:
        headings = [fallback_title]

    return headings, notes


def _format_prior_answer_note(conversation_memory: dict) -> str:
    """Short instruction telling the writer what NOT to restate."""
    prior = (conversation_memory or {}).get("prior_answer_summary") or ""
    prior = prior.strip()
    if not prior or len(prior) < 60:
        return ""
    return (
        "\n\n## What the user already knows from the prior turn (do NOT restate)\n"
        "The last assistant answer covered:\n"
        f"---\n{prior[:900]}\n---\n"
        "Treat this as common ground. If the current question is a follow-up, "
        "lead with genuinely NEW material (new entities, new mechanisms, new "
        "magnitudes, new caveats). A brief one-line recap at the very top is "
        "fine if it improves continuity, but do NOT re-bullet points from the "
        "prior answer. Restating prior material is a failure."
    )


def _format_intent_style_note(intent_plan: dict) -> str:
    """Translate planner's answer_style into concrete writing rules."""
    style = (intent_plan or {}).get("answer_style", "") or ""
    style = str(style).strip().lower()
    if style == "recommendation":
        # Auto-pivot framing for intervention queries with an
        # identifiable context. The fact registry, source mapping, and
        # citation validator all run unchanged — this only changes
        # voice and the closing-section header. The bottom-line
        # whitelist in run_draft_stage accepts both `## Bottom line`
        # and `## Next steps` so the writer can pick either header
        # without downstream rejection.
        return (
            "\n\n## Stylistic target -- RECOMMENDATION FRAMING\n"
            "The Planner classified this as a RECOMMENDATION FOR A PROJECT "
            "CONTEXT. Frame the answer as actionable, evidence-grounded "
            "recommendations drawn from prior projects -- NOT a neutral "
            "literature review.\n\n"
            "**Lead sentence (mandatory).** Open with one or two sentences "
            "naming the user's context (geography / target population / "
            "problem) and the highest-evidence intervention archetypes for "
            "that context. Example: \"For under-5 acute malnutrition in "
            "northern Nigeria, the highest-evidence options are CMAM with "
            "RUTF (treatment) and community-led IYCF counseling "
            "(prevention), based on N USAID-evaluated programs across "
            "[Country], [Country], and [Country].\"\n\n"
            "**Per-bullet recommendation card.** Inside each section, "
            "frame each bullet as a recommendation, not as a finding:\n"
            "  - **Recommend:** <intervention name>\n"
            "    - Evidence strength: Strong / Moderate / Emerging "
            "(infer from sample sizes, statistical significance, and "
            "number of supporting projects in the fact registry).\n"
            "    - Based on <N> similar projects: cite each by project "
            "name, country, and year/scale where available -- pull these "
            "from `mapped_sources`. Use inline ``[N]`` citations on the "
            "project names.\n"
            "    - Why it works: mechanism in one sentence, drawn from "
            "the cited sources.\n"
            "    - Caveats: where it has failed or is context-bound, "
            "with a citation.\n"
            "Each recommendation MUST cite at least 2 source projects "
            "from the fact registry (or 1 plus an explicit \"single "
            "source\" caveat). Bullets that do not meet that bar get "
            "stripped by the citation validator.\n\n"
            "**Closing section (mandatory).** Replace the standard "
            "`## Bottom line` with `## Next steps` containing 3-5 "
            "prioritized actionable steps. Each step must (a) reference "
            "at least one source project by ID, and (b) clearly state "
            "why it is the next-best move given the user's context. "
            "Use ordered list (1., 2., 3., ...). Do NOT use the verbose "
            "form `## Recommended next steps for your context` -- "
            "`## Next steps` is the canonical short label.\n\n"
            "Section headings stay topical (e.g. \"Acute malnutrition "
            "treatment\"); the recommendation framing is conveyed by the "
            "lead sentence and per-bullet cards, not by renaming "
            "sections."
        )
    if style in ("proposal", "comprehensive"):
        return (
            "\n\n## Stylistic target\n"
            "The Planner classified this as a COMPREHENSIVE PROPOSAL. Produce a "
            "wide-coverage answer that names concrete interventions / options / "
            "recommendations, not a single case study. Multiple sections, rich "
            "bullets, and a synthesizing Bottom line are required."
        )
    if style in ("deep_dive", "case_study"):
        return (
            "\n\n## Stylistic target\n"
            "The Planner classified this as a DEEP DIVE on one entity. Go deep "
            "on mechanism, magnitude, setting, and caveat for that entity. "
            "Cross-cutting comparisons should be brief."
        )
    return ""


def _format_fact_registry_block(fact_registry: list[dict]) -> str:
    """Render the fact registry as the PRIMARY input to the draft prompt."""
    if not fact_registry:
        return "(no canonical facts; fall back to raw sources below)"
    lines: list[str] = []
    for i, f in enumerate(fact_registry, start=1):
        ids = "".join(f"[{sid}]" for sid in f.get("supporting_ids", []))
        claim = (f.get("claim") or "").strip()
        entity = (f.get("entity") or "").strip()
        magnitude = (f.get("magnitude") or "").strip()
        category = (f.get("category") or "other").strip()
        confidence = (f.get("confidence") or "low").strip()
        meta_bits = []
        if entity:
            meta_bits.append(f"entity: {entity}")
        if magnitude:
            meta_bits.append(f"magnitude: {magnitude}")
        meta_bits.append(f"category: {category}")
        meta_bits.append(f"confidence: {confidence}")
        meta = "; ".join(meta_bits)
        lines.append(f"F{i}. {claim} {ids}\n    ({meta})")
    return "\n".join(lines)


def _format_mapped_blocks_for_draft(mapped: list[dict]) -> str:
    """Compact per-source blocks so the draft prompt can look up depth
    material (mechanism / magnitude / setting / caveat) that the fact
    registry summarized. Truncated vs. the old reducer to make room for
    the fact registry.
    """
    blocks: list[str] = []
    for m in mapped:
        findings = "\n".join(f"    - {f}" for f in (m.get("key_findings") or []))
        mechanism = (m.get("mechanism") or "").strip()
        effect_size = (m.get("effect_size") or "").strip()
        population = (m.get("population_setting") or "").strip()
        caveats = (m.get("caveats") or "").strip()
        block = (
            f"[{m['source_id']}] {m.get('title', '')}\n"
            f"  Type: {m.get('type', 'kb')}\n"
            f"  Key findings:\n{findings or '    (none)'}\n"
            f"  Evidence: {(m.get('evidence', '') or '')[:700]}\n"
            f"  Mechanism: {mechanism or '(not stated)'}\n"
            f"  Effect size: {effect_size or '(not quantified)'}\n"
            f"  Setting: {population or '(not specified)'}\n"
            f"  Caveats: {caveats or '(none noted)'}"
        )
        blocks.append(block)
    return "\n\n".join(blocks)


def _writer_multi_pass_enabled() -> bool:
    """Outline -> per-section -> polish writer pipeline.

    Default ON. Set ``DECIPHER_WRITER_MULTI_PASS=0`` (or
    ``false``/``off``/``no``) to fall back to the single-prompt
    :func:`run_draft_stage` baseline."""
    return (os.environ.get("DECIPHER_WRITER_MULTI_PASS", "1") or "").strip().lower() not in (
        "0", "false", "off", "no",
    )


def _long_form_research_enabled() -> bool:
    """``DECIPHER_LONG_FORM_RESEARCH`` controls whether
    ``answer_style="deep_research"`` and ``answer_style="recommendation"``
    answers expand to Claude-style ~2500-3500 word reports.

    When ON (default), the writer prompts demand:
      - a top-of-answer ``## Summary`` (3-5 sentences),
      - a ``## Context and evidence base`` paragraph,
      - 4-6 topical sections with 4-6 bullets at 100-160 words each
        (vs. today's 3-4 bullets at 50-90 words),
      - a ``## Limitations and caveats`` block,
      - and an expanded closing (5-7 items at 50-100 words each).
        Recommendation-style answers use ``## Next steps`` for the
        closing instead of ``## Bottom line`` (the verbose
        ``## Recommended next steps for your context`` is explicitly
        retired).

    When OFF, the writer reverts to the prior shape exactly: shorter
    bullets, 3-4 per section, no exec summary / context / limitations
    blocks, 3-4 closing bullets. Both single-pass ``run_draft_stage``
    and the multi-pass ``_run_outline_pass`` / ``_run_section_pass``
    / ``_run_polish_pass`` chain branch off the same flag, so flipping
    one env var restores pre-fix behavior end-to-end.

    Concise / realtime / simple_fact / conversational answers are
    UNAFFECTED by this flag — they don't go through ``run_draft_stage``
    at all.
    """
    return (os.environ.get("DECIPHER_LONG_FORM_RESEARCH", "1") or "").strip().lower() not in (
        "0", "false", "off", "no",
    )


def _is_long_form_style(intent_plan: dict) -> bool:
    """True when the answer should use the long-form Claude-style shape.
    Combines the feature flag with the planner's answer_style — only
    deep_research and recommendation get the long-form treatment.
    """
    if not _long_form_research_enabled():
        return False
    style = (intent_plan or {}).get("answer_style", "") or ""
    style = str(style).strip().lower()
    return style in ("deep_research", "recommendation")


_OUTLINE_SCHEMA = {
    "type": "object",
    "properties": {
        "lead_fact_id": {"type": "integer"},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string"},
                    "fact_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                    },
                },
                "required": ["heading", "fact_ids"],
            },
        },
        "bottom_line_fact_ids": {
            "type": "array",
            "items": {"type": "integer"},
        },
        # Recommendation pivot: when answer_style="recommendation",
        # callers may use this field instead of (or in addition to)
        # `bottom_line_fact_ids` to anchor the "Recommended next
        # steps for your context" closing. Optional; the outline
        # validator falls back to bottom_line_fact_ids if absent.
        "recommended_next_steps_fact_ids": {
            "type": "array",
            "items": {"type": "integer"},
        },
        # Long-form Claude-style scaffolding (DECIPHER_LONG_FORM_RESEARCH).
        # When ON, the outliner is asked to assign facts to three new
        # cross-cutting buckets so the polish pass can write the
        # executive summary, context paragraph, and limitations block
        # off pre-vetted IDs. All optional — when missing, the polish
        # pass falls back to defaults derived from lead_fact_id and
        # the section assignments (executive summary uses the highest-
        # magnitude facts; limitations pulls from caveats fields).
        "executive_summary_fact_ids": {
            "type": "array",
            "items": {"type": "integer"},
        },
        "context_summary_fact_ids": {
            "type": "array",
            "items": {"type": "integer"},
        },
        "limitations_fact_ids": {
            "type": "array",
            "items": {"type": "integer"},
        },
    },
    "required": ["sections"],
}


def _format_facts_compact(facts: list[dict]) -> str:
    """One-line-per-fact rendering for the outline prompt. Smaller than
    the full draft block so the outliner can see the whole registry
    without context bloat."""
    lines: list[str] = []
    for i, f in enumerate(facts, start=1):
        ids = "".join(f"[{x}]" for x in f.get("supporting_ids") or [])
        claim = (f.get("claim") or "").strip()
        magnitude = (f.get("magnitude") or "").strip()
        category = (f.get("category") or "other").strip()
        confidence = (f.get("confidence") or "low").strip()
        tail_bits = []
        if magnitude:
            tail_bits.append(f"mag={magnitude}")
        if category and category != "other":
            tail_bits.append(f"cat={category}")
        tail_bits.append(f"conf={confidence}")
        tail = "; ".join(tail_bits)
        lines.append(f"F{i}. {claim} {ids}  ({tail})")
    return "\n".join(lines)


def _run_outline_pass(
    query: str,
    headings: list[str],
    fact_registry: list[dict],
    answer_style: str = "",
    is_long_form: bool = False,
) -> dict | None:
    """Pass 1 of the multi-pass writer. Asks Nova to assign canonical
    facts to sections, pick the lead-paragraph fact, and select a
    cross-cutting set for the Bottom line. Returns a normalized dict
    of ``{lead_fact_id, sections: [{heading, fact_ids}], bottom_line_fact_ids,
    executive_summary_fact_ids, context_summary_fact_ids,
    limitations_fact_ids}`` or None on failure (caller should fall
    back to the single-pass path).

    When ``answer_style="recommendation"``, the outline prompt is
    reframed: facts are picked for their value as recommendation cards
    (named intervention + per-project evidence), and the closing slot
    is asked for as ``recommended_next_steps_fact_ids`` so the polish
    pass renders a ``## Next steps`` block instead of the standard
    ``## Bottom line``. (The legacy verbose closing
    ``## Recommended next steps for your context`` was renamed to
    ``## Next steps`` for a less bureaucratic chat voice; the
    fact-id key kept its name to avoid an outline-schema break.)

    When ``is_long_form=True``, the outliner is also asked to assign
    facts to ``executive_summary_fact_ids`` (highest-magnitude
    headline facts), ``context_summary_fact_ids`` (facts that
    establish the geography / population / evidence base scope),
    and ``limitations_fact_ids`` (facts whose caveats fields are
    non-empty). The polish pass uses these to render the Summary,
    Context and evidence base, and Limitations and caveats blocks.
    All three are optional; the polish pass falls back to sensible
    defaults when missing.
    """
    if not fact_registry or not headings:
        return None

    facts_block = _format_facts_compact(fact_registry)
    plan_block = "\n".join(f"  {i + 1}. {h}" for i, h in enumerate(headings))
    is_recommend = (answer_style or "").strip().lower() == "recommendation"
    closing_field = (
        "recommended_next_steps_fact_ids" if is_recommend else "bottom_line_fact_ids"
    )
    closing_purpose = (
        "actionable next-step recommendations the user can take in their "
        "context (each step anchored to one or more cited projects)"
        if is_recommend
        else "synthesis takeaways"
    )
    style_hint = (
        "\n\nThis answer will be formatted as RECOMMENDATIONS GROUNDED IN "
        "PRIOR PROJECTS. Prefer facts that name a concrete intervention + "
        "country + outcome over abstract literature claims. The closing "
        "slot is `recommended_next_steps_fact_ids` (5-7 IDs if long-form, "
        "3-5 otherwise) — pick facts that carry the strongest evidence "
        "and span multiple sections, so the closing reads as prioritized "
        "actionable steps."
        if is_recommend
        else ""
    )

    # Long-form scaffolding: ask the outliner for three additional
    # cross-cutting buckets that anchor the executive summary, context
    # paragraph, and limitations block. Listed as JSON-shape additions
    # + dedicated rule lines so the prompt stays readable.
    if is_long_form:
        long_form_shape = (
            ',\n  "executive_summary_fact_ids": [<2-3 F{N} integers — the '
            "highest-magnitude facts that anchor the lead executive "
            'summary>],\n  "context_summary_fact_ids": [<1-2 F{N} integers — '
            "facts that establish the geography / target population / "
            'problem scope>],\n  "limitations_fact_ids": [<3-5 F{N} '
            "integers — facts whose caveats fields name a non-trivial "
            "limitation: small N, single-country, missing cost data, "
            "outcome-window mismatch, security / access constraints, "
            "etc.>]"
        )
        long_form_rules = (
            "\n- executive_summary_fact_ids should pull 2-3 facts with "
            "non-empty `mag=` and `conf=high` or `conf=med` — these are "
            "the headline statistics for the answer.\n"
            "- context_summary_fact_ids should pull 1-2 facts that name "
            "the geography / population / sector boundary the user is "
            "asking about. If no fact is purely scope-setting, pick the "
            "most context-rich fact from the registry.\n"
            "- limitations_fact_ids should pull facts where the source's "
            "caveat is itself the takeaway (e.g. \"only one program, "
            "small N\", \"effect not measured at 12 months\", \"access "
            "blocked by security\"). Prefer facts that span different "
            "sections."
        )
        bottom_line_count_hint = "5-7" if is_recommend else "5-7"
    else:
        long_form_shape = ""
        long_form_rules = ""
        bottom_line_count_hint = "3-4"

    prompt = f"""You are planning a research synthesis. The synthesizer below will
turn this outline into prose; your only job is to ASSIGN facts to sections.

User question: {query}

Required section headings (in order):
{plan_block}

Canonical facts (each F{{N}} carries pre-vetted supporting source IDs in [brackets]):
{facts_block}{style_hint}

Return JSON with this shape:
{{
  "lead_fact_id": <integer F{{N}} for a single high-confidence fact whose magnitude anchors the lead paragraph>,
  "sections": [
    {{
      "heading": "<exact heading text from the list above>",
      "fact_ids": [<F{{N}} integers — 2-5 facts per section, by relevance>]
    }},
    ...
  ],
  "{closing_field}": [<{bottom_line_count_hint} F{{N}} integers spanning multiple sections — these are the {closing_purpose}>]{long_form_shape}
}}

Rules:
- Use ONLY the F{{N}} integers shown above. Do not invent fact IDs.
- Each section must have at least 1 fact_id; prefer 2-5.
- A fact can appear in multiple sections only if it's genuinely cross-cutting (most facts should be assigned to ONE section).
- The lead_fact_id should have a non-empty `mag=` and high or medium confidence.
- {closing_field} should pull from 2+ different sections.
- The headings array MUST exactly match (and only contain headings from) the list above.{long_form_rules}
"""
    try:
        if structured_outputs_enabled():
            parsed = call_nova_pro_structured(
                prompt,
                json_schema=_OUTLINE_SCHEMA,
                system_prompt=(
                    "You build outlines. Return only the JSON tool call. "
                    "Use only F{N} integers from the registry above."
                ),
                max_tokens=900,
                temperature=0.1,
            )
        else:
            from app.services.llm import call_nova_pro as _cnp
            from app.services.llm import parse_json_response as _pjr
            raw = _cnp(
                prompt,
                system_prompt=(
                    "You build outlines. Return valid JSON only. "
                    "Use only F{N} integers from the registry above."
                ),
                max_tokens=900,
                temperature=0.1,
            )
            parsed = _pjr(raw)
            if not isinstance(parsed, dict):
                return None
    except Exception as e:
        sys.stderr.write(f"[writer.outline] failed: {e}\n")
        sys.stderr.flush()
        return None

    valid_fact_ids = set(range(1, len(fact_registry) + 1))
    raw_sections = parsed.get("sections") or []
    if not isinstance(raw_sections, list) or not raw_sections:
        return None

    cleaned_sections: list[dict] = []
    heading_norm = [_normalize_heading(h) for h in headings]
    for s in raw_sections:
        if not isinstance(s, dict):
            continue
        h = str(s.get("heading", "")).strip()
        if not h:
            continue
        h_norm = _normalize_heading(h)
        if h_norm not in heading_norm:
            continue
        ids = []
        for x in s.get("fact_ids") or []:
            try:
                ix = int(x)
            except (TypeError, ValueError):
                continue
            if ix in valid_fact_ids and ix not in ids:
                ids.append(ix)
        if not ids:
            continue
        cleaned_sections.append({"heading": h, "fact_ids": ids})

    if not cleaned_sections:
        return None

    seen_headings = {_normalize_heading(s["heading"]) for s in cleaned_sections}
    for h in headings:
        if _normalize_heading(h) not in seen_headings:
            cleaned_sections.append({"heading": h, "fact_ids": []})

    cleaned_sections.sort(
        key=lambda s: heading_norm.index(_normalize_heading(s["heading"]))
    )

    try:
        lead_fact_id = int(parsed.get("lead_fact_id"))
    except (TypeError, ValueError):
        lead_fact_id = 0
    if lead_fact_id not in valid_fact_ids:
        lead_fact_id = 1 if 1 in valid_fact_ids else (
            next(iter(valid_fact_ids)) if valid_fact_ids else 0
        )

    # Accept either the standard `bottom_line_fact_ids` or, when the
    # outline pass was prompted in recommendation mode, the new
    # `recommended_next_steps_fact_ids`. Both populate the same
    # downstream slot — the polish pass decides which header to render
    # based on `answer_style`.
    bl_ids: list[int] = []
    raw_closing = (
        parsed.get("recommended_next_steps_fact_ids")
        or parsed.get("bottom_line_fact_ids")
        or []
    )
    for x in raw_closing:
        try:
            ix = int(x)
        except (TypeError, ValueError):
            continue
        if ix in valid_fact_ids and ix not in bl_ids:
            bl_ids.append(ix)
    bl_cap = 7 if is_long_form else 5
    if not bl_ids:
        bl_ids = [s["fact_ids"][0] for s in cleaned_sections if s["fact_ids"]][:bl_cap]

    def _coerce_id_list(raw, cap: int) -> list[int]:
        out: list[int] = []
        if not isinstance(raw, list):
            return out
        for x in raw:
            try:
                ix = int(x)
            except (TypeError, ValueError):
                continue
            if ix in valid_fact_ids and ix not in out:
                out.append(ix)
            if len(out) >= cap:
                break
        return out

    exec_ids = _coerce_id_list(parsed.get("executive_summary_fact_ids"), 4)
    ctx_ids = _coerce_id_list(parsed.get("context_summary_fact_ids"), 3)
    lim_ids = _coerce_id_list(parsed.get("limitations_fact_ids"), 6)

    # Long-form fallbacks: if the outliner didn't populate the new
    # buckets (e.g. because we're running on a stale Bedrock cache or
    # the structured-output schema was ignored), derive defaults so
    # the polish pass always has something to anchor on.
    if is_long_form:
        if not exec_ids:
            # Highest-magnitude facts: those with a non-empty magnitude
            # field, ranked by confidence desc then by registry order.
            ranked = sorted(
                [
                    (i, f) for i, f in enumerate(fact_registry, start=1)
                    if (f.get("magnitude") or "").strip()
                ],
                key=lambda t: (
                    {"high": 0, "med": 1, "medium": 1, "low": 2}.get(
                        (t[1].get("confidence") or "low").strip().lower(), 2,
                    ),
                    t[0],
                ),
            )
            exec_ids = [i for i, _ in ranked[:3]]
            if not exec_ids and lead_fact_id:
                exec_ids = [lead_fact_id]
        if not ctx_ids and exec_ids:
            ctx_ids = [exec_ids[0]]
        if not lim_ids:
            # Pull facts whose registry caveat is the takeaway.
            lim_ids = [
                i for i, f in enumerate(fact_registry, start=1)
                if (f.get("caveats") or "").strip()
            ][:5]

    return {
        "lead_fact_id": lead_fact_id,
        "sections": cleaned_sections,
        "bottom_line_fact_ids": bl_ids[:bl_cap],
        "executive_summary_fact_ids": exec_ids,
        "context_summary_fact_ids": ctx_ids,
        "limitations_fact_ids": lim_ids,
    }


def _format_facts_for_section(
    fact_ids: list[int],
    fact_registry: list[dict],
    mapped: list[dict],
) -> str:
    """Render the fact + per-source depth fields the section drafter
    needs. Restricts the source blocks to those cited by the assigned
    facts so the section prompt doesn't carry the entire mapped roster.
    """
    if not fact_ids:
        return "(no facts)"
    lines: list[str] = []
    cited_source_ids: set[int] = set()
    for fid in fact_ids:
        if fid < 1 or fid > len(fact_registry):
            continue
        f = fact_registry[fid - 1]
        ids = f.get("supporting_ids") or []
        cit = "".join(f"[{i}]" for i in ids)
        for sid in ids:
            try:
                cited_source_ids.add(int(sid))
            except (TypeError, ValueError):
                continue
        claim = (f.get("claim") or "").strip()
        entity = (f.get("entity") or "").strip()
        magnitude = (f.get("magnitude") or "").strip()
        category = (f.get("category") or "other").strip()
        confidence = (f.get("confidence") or "low").strip()
        meta_bits = []
        if entity:
            meta_bits.append(f"entity: {entity}")
        if magnitude:
            meta_bits.append(f"magnitude: {magnitude}")
        meta_bits.append(f"category: {category}")
        meta_bits.append(f"confidence: {confidence}")
        lines.append(f"F{fid}. {claim} {cit}\n    ({'; '.join(meta_bits)})")

    sources_block: list[str] = []
    for m in mapped:
        try:
            sid = int(m.get("source_id"))
        except (TypeError, ValueError):
            continue
        if sid not in cited_source_ids:
            continue
        findings = "\n".join(f"      - {f}" for f in (m.get("key_findings") or [])[:4])
        mechanism = (m.get("mechanism") or "").strip()
        effect_size = (m.get("effect_size") or "").strip()
        population = (m.get("population_setting") or "").strip()
        caveats = (m.get("caveats") or "").strip()
        sources_block.append(
            f"  [{sid}] {m.get('title', '')}\n"
            f"    Mechanism: {mechanism or '(not stated)'}\n"
            f"    Effect size: {effect_size or '(not quantified)'}\n"
            f"    Setting: {population or '(not specified)'}\n"
            f"    Caveats: {caveats or '(none noted)'}\n"
            f"    Key findings:\n{findings or '      (none)'}"
        )

    out = "Canonical facts to use:\n" + "\n".join(lines)
    if sources_block:
        out += "\n\nCited source depth fields (the ONLY place to draw mechanism / magnitude / caveat from):\n" + "\n\n".join(sources_block)
    return out


def _run_section_pass(
    query: str,
    heading: str,
    fact_ids: list[int],
    fact_registry: list[dict],
    mapped: list[dict],
    answer_style: str = "",
    is_long_form: bool = False,
) -> str:
    """Pass 2: draft ONE section. Returns the bullet block (no heading)
    so the assembler can emit consistent ``## heading`` markers.

    Returns an empty string on failure; caller treats that as
    "section is empty, drop it".

    When ``answer_style="recommendation"``, the bullet shape is
    swapped from the standard finding bullet (50-90 words; what,
    mechanism, magnitude, caveat) to a recommendation card
    (``**Recommend:** <name>`` + Evidence strength + Based on N
    projects + Why it works + Caveats). Multi-pass section drafts
    otherwise produce flat findings with no recommendation framing,
    even though the polish pass renders the recommendation closing —
    the section pass needs the same style awareness to keep voice
    consistent across the whole answer.

    When ``is_long_form=True``, bullets expand from 50-90 words to
    100-160 words, the section produces 4-6 bullets instead of one
    per fact (allowing multi-fact bullets when facts cluster), and
    the standard finding shape adds an ``Implementation lever`` line
    (who delivers it, at what scale). The recommendation card adds
    a ``Why it works`` two-sentence expansion and an
    ``Implementation lever`` line.
    """
    if not fact_ids:
        return ""
    facts_block = _format_facts_for_section(fact_ids, fact_registry, mapped)

    is_recommend = (answer_style or "").strip().lower() == "recommendation"
    if is_recommend:
        if is_long_form:
            bullet_rules = (
                "- Emit **4-6 bullets** for this section. If there are fewer "
                "than 4 facts assigned, you may combine related facts into a "
                "single bullet (cite all supporting IDs); never duplicate the "
                "same fact across two bullets.\n"
                "- Each bullet is a RECOMMENDATION CARD (not a finding). "
                "Format each bullet as a SINGLE markdown bullet line "
                "containing this multi-line content (use `\\n  ` for "
                "indented sub-lines so it renders as one card):\n"
                "    - `- **Recommend:** <intervention name>`\n"
                "    - `  - Evidence strength: Strong | Moderate | "
                "Emerging` (infer Strong from named effect-size + multiple "
                "projects + significance, Moderate from single project + "
                "magnitude, Emerging from qualitative-only findings).\n"
                "    - `  - Based on <N> similar projects: <project "
                "title> (<country/setting> [A]); <project title> "
                "([B]); ...` — ONE inline citation per project; pull "
                "titles + settings from the cited source's `Setting` "
                "and the source-list block above. N = number of "
                "supporting_ids.\n"
                "    - `  - Why it works: <2-sentence mechanism, "
                "paraphrasing the cited source's Mechanism field, "
                "AND naming the population/setting in which it was "
                "demonstrated>`.\n"
                "    - `  - Caveats: <where it failed or is "
                "context-bound, with the same citations>` OR `Caveats: "
                "(none noted)` if the source's Caveats field is empty.\n"
                "    - `  - Implementation lever: <one clause naming "
                "who delivers it (community health workers, "
                "facility-based clinicians, ag extension agents, "
                "etc.), at what scale (district, national, single "
                "facility), and the input the user would need to "
                "secure (training cohort, RUTF supply chain, "
                "behavior-change media, etc.)>` — drawn from the "
                "cited source's depth fields.\n"
                "- The whole card MUST be 100-160 words across all sub-lines.\n"
                "- Citations: use ONLY the source IDs shown in each "
                "fact's `[brackets]`. Never add a citation to a source "
                "not listed for that fact.\n"
                "- Anti-projection: if F{N}'s magnitude field is empty, "
                "you may NOT invent one — instead say `Evidence "
                "strength: Emerging` and describe qualitatively in `Why "
                "it works`.\n"
                "- No section headings, no lead paragraph, no "
                "introductory sentence — output JUST the recommendation "
                "cards."
            )
        else:
            bullet_rules = (
                "- One bullet per canonical fact (F{N}), in the order given.\n"
                "- Each bullet is a RECOMMENDATION CARD (not a finding). "
                "Format the bullet as a SINGLE markdown bullet line "
                "containing this multi-line content (use `\\n  ` for "
                "indented sub-lines so it renders as one card):\n"
                "    - `- **Recommend:** <intervention name>`\n"
                "    - `  - Evidence strength: Strong | Moderate | "
                "Emerging` (infer Strong from named effect-size + multiple "
                "projects + significance, Moderate from single project + "
                "magnitude, Emerging from qualitative-only findings).\n"
                "    - `  - Based on <N> similar projects: <project "
                "title> (<country/setting> [A]); <project title> "
                "([B]); ...` — ONE inline citation per project; pull "
                "titles + settings from the cited source's `Setting` "
                "and the source-list block above. N = number of "
                "supporting_ids.\n"
                "    - `  - Why it works: <one-sentence mechanism, "
                "paraphrasing the cited source's Mechanism field>`.\n"
                "    - `  - Caveats: <where it failed or is "
                "context-bound, with the same citations>` OR `Caveats: "
                "(none noted)` if the source's Caveats field is empty.\n"
                "- Citations: use ONLY the source IDs shown in each "
                "fact's `[brackets]`. Never add a citation to a source "
                "not listed for that fact.\n"
                "- Anti-projection: if F{N}'s magnitude field is empty, "
                "you may NOT invent one — instead say `Evidence "
                "strength: Emerging` and describe qualitatively in `Why "
                "it works`.\n"
                "- No section headings, no lead paragraph, no "
                "introductory sentence — output JUST the recommendation "
                "cards."
            )
    else:
        if is_long_form:
            bullet_rules = (
                "- Emit ONLY bullet lines, each starting with `- `.\n"
                "- Emit **4-6 bullets** for this section. If there are fewer "
                "than 4 facts assigned, you may combine related facts into "
                "a single bullet (cite all supporting IDs); never duplicate "
                "the same fact across two bullets.\n"
                "- Each bullet MUST be **100-160 words** and pack FIVE things:\n"
                "    (a) WHAT — the specific intervention / claim from the canonical fact,\n"
                "    (b) MECHANISM — 1-2 sentences paraphrasing the cited source's `Mechanism` field,\n"
                "    (c) MAGNITUDE/SETTING — a concrete number / range / population from `Effect size` or `Setting`,\n"
                "    (d) CAVEAT — when the cited source notes one (where it failed, who it didn't reach, what was unmeasured),\n"
                "    (e) IMPLEMENTATION LEVER — one clause naming who delivers it (community health workers, facility clinicians, ag extension agents, etc.), at what scale (district, national, single facility), and the input the user would need to secure.\n"
                "- Citations: use ONLY the source IDs shown in each fact's `[brackets]`. Never add a citation to a source not listed for that fact.\n"
                "- Citation depth: `[A]` for single-source facts, `[A][B]` for two-source facts. NEVER stack 3+.\n"
                "- Anti-projection: if F{N}'s magnitude field is empty, you may NOT invent one. State the claim qualitatively instead.\n"
                "- No section headings, no lead paragraph, no introductory sentence — output JUST the bullets."
            )
        else:
            bullet_rules = (
                "- Emit ONLY bullet lines, each starting with `- `.\n"
                "- One bullet per canonical fact (F{N}), in the order given.\n"
                "- Each bullet MUST be 50-90 words and pack:\n"
                "    (a) WHAT — the specific intervention / claim from the canonical fact,\n"
                "    (b) MECHANISM — paraphrase the cited source's `Mechanism` field,\n"
                "    (c) MAGNITUDE/SETTING — a concrete number / range / population from `Effect size` or `Setting`,\n"
                "    (d) CAVEAT — when the cited source notes one.\n"
                "- Citations: use ONLY the source IDs shown in each fact's `[brackets]`. Never add a citation to a source not listed for that fact.\n"
                "- Citation depth: `[A]` for single-source facts, `[A][B]` for two-source facts. NEVER stack 3+.\n"
                "- Anti-projection: if F{N}'s magnitude field is empty, you may NOT invent one. State the claim qualitatively instead.\n"
                "- No section headings, no lead paragraph, no introductory sentence — output JUST the bullets."
            )

    prompt = f"""You are drafting ONE section of a research synthesis. The lead
paragraph and {('Next steps' if is_recommend else 'Bottom line')} are written elsewhere — your output is
JUST the bullets for this section.

User question: {query}

Section heading: {heading}

{facts_block}

Output rules (strict):
{bullet_rules}
"""
    try:
        body = call_nova_pro(
            prompt,
            system_prompt=(
                "You draft research bullets. Output ONLY the bullets for the "
                "given section. No prose, no heading."
            ),
            # Long-form sections produce 4-6 bullets at 100-160 words
            # each (400-960 words ≈ 600-1500 output tokens), so the
            # 1200-token cap clips them mid-bullet. Bump to 2400 when
            # long-form is on; keep the tight cap otherwise to avoid
            # over-spending on the standard shape.
            max_tokens=2400 if is_long_form else 1200,
            temperature=0.2,
        )
    except Exception as e:
        sys.stderr.write(
            f"[writer.section] failed for {heading[:60]!r}: {e}\n"
        )
        sys.stderr.flush()
        return ""

    body = (body or "").strip()
    cleaned: list[str] = []
    for line in body.split("\n"):
        s = line.strip()
        if not s:
            continue
        if s.startswith("##"):
            continue
        if s.startswith(("- ", "* ")):
            cleaned.append("- " + s[2:].strip())
            continue
        if s.startswith("•"):
            cleaned.append("- " + s[1:].strip())
            continue
    return "\n".join(cleaned)


def _run_polish_pass(
    query: str,
    sections: list[tuple[str, str]],
    lead_fact: dict | None,
    bottom_line_facts: list[dict],
    mapped: list[dict],
    answer_style: str = "",
) -> tuple[str, str]:
    """Pass 3: write the lead paragraph and Bottom line bullets.

    Returns ``(lead_paragraph, bottom_line_block)`` — the assembler
    splices them around the section bodies.

    The polish pass operates in a tiny prompt (the bodies of the
    sections plus the bottom-line facts) so it has full visibility
    into what the lead/Bottom line should synthesize without paying
    for the full mapped-source roster.

    When ``answer_style="recommendation"``, the closing block is
    emitted as ``## Next steps`` with prioritized, ordered,
    project-anchored next-best-moves rather than the standard
    cross-cutting Bottom line bullets.
    """
    body_summary = "\n\n".join(
        f"## {h}\n{b}" for h, b in sections if b
    ) or "(no body yet)"

    lead_fact_block = ""
    if lead_fact:
        ids = "".join(f"[{i}]" for i in lead_fact.get("supporting_ids") or [])
        lead_fact_block = (
            f"Lead fact: {lead_fact.get('claim','')} {ids}\n"
            f"  magnitude: {lead_fact.get('magnitude','') or '(none)'}\n"
            f"  entity: {lead_fact.get('entity','') or '(none)'}"
        )
    bl_block: list[str] = []
    for f in bottom_line_facts[:5]:
        ids = "".join(f"[{i}]" for i in f.get("supporting_ids") or [])
        bl_block.append(
            f"- {f.get('claim','')} {ids}  "
            f"(magnitude: {f.get('magnitude','') or '(none)'}; "
            f"entity: {f.get('entity','') or '(none)'})"
        )
    bl_text = "\n".join(bl_block) or "(none)"

    is_recommend = (answer_style or "").strip().lower() == "recommendation"
    if is_recommend:
        closing_header = "## Next steps"
        closing_label = "Next steps"
        closing_rules = (
            "- Then `## Next steps` followed by "
            "3-5 ORDERED items (`1. `, `2. `, `3. `, ...). Each item:\n"
            "  - 25-50 words.\n"
            "  - States a concrete next-best move for the user, framed as "
            "an action the user can take given their context.\n"
            "  - References at least one prior project by inline citation "
            "`[A]` (and at most 2: `[A][B]`).\n"
            "  - Briefly states WHY it is the next-best move (mechanism or "
            "evidence strength), drawn from the cited project(s).\n"
            "  - Items must be PRIORITIZED — item 1 is the highest-evidence "
            "/ highest-leverage move; item 5 is the lowest.\n"
            "- No other text. No prose between the lead and the closing "
            "block. No closing remarks.\n"
            f"- Output ONLY: lead paragraph + blank line + `{closing_header}` block."
        )
        closing_anchor_label = (
            "Next steps anchor facts (use these to ground the prioritized items):"
        )
    else:
        closing_header = "## Bottom line"
        closing_label = "Bottom line"
        closing_rules = (
            "- Then `## Bottom line` followed by 3-4 bullets. Each bullet:\n"
            "  - Starts with `- `, 25-45 words.\n"
            "  - Synthesizes evidence (NOT a recap of one section). Each "
            "bullet must combine reasoning from multiple body sections.\n"
            "  - Cites at most 2 sources `[A][B]`.\n"
            "- No other text. No prose between the lead and the Bottom line. No closing remarks.\n"
            "- Output ONLY: lead paragraph + blank line + `## Bottom line` block."
        )
        closing_anchor_label = "Bottom line: synthesize across sections. Suggested anchor facts (cross-cutting):"

    prompt = f"""You are writing the LEAD PARAGRAPH and the {closing_label.upper()} block of a
research synthesis whose body sections are already drafted below.

User question: {query}

Body sections (already written, do NOT rewrite):
---
{body_summary}
---

Lead paragraph guidance:
{lead_fact_block or '(no lead fact provided; pick the most quotable single magnitude from the body)'}

{closing_anchor_label}
{bl_text}

Output:
- FIRST: a 2-3 sentence lead paragraph that frames the question and contains exactly ONE inline citation. Start with the very first word of the sentence — no `Lead:` / `Opening:` / `Summary:` label.
- Then a single blank line.
{closing_rules}
"""
    try:
        out = call_nova_pro(
            prompt,
            system_prompt=(
                f"You write lead paragraphs and {closing_label} blocks. Output ONLY "
                f"the lead + {closing_label} block. No section bodies."
            ),
            max_tokens=900,
            temperature=0.2,
        )
    except Exception as e:
        sys.stderr.write(f"[writer.polish] failed: {e}\n")
        sys.stderr.flush()
        return "", ""

    out = (out or "").strip()
    out = _strip_lead_label(out)
    if closing_header in out:
        lead, _, bl = out.partition(closing_header)
        return lead.strip(), closing_header + "\n" + bl.strip()
    lower_marker = closing_header.lower()
    if lower_marker in out.lower():
        idx = out.lower().find(lower_marker)
        lead = out[:idx].strip()
        bl = out[idx:]
        return lead, bl.strip()
    # Recommendation runs may also be salvageable from a stray
    # `## Bottom line` or the legacy verbose
    # `## Recommended next steps for your context` if the model
    # ignored the canonical short header. Treat that as the closing
    # block and rewrite the header to the canonical short form so
    # downstream whitelists stay consistent.
    if is_recommend:
        for stray in ("## Recommended next steps for your context", "## Bottom line"):
            if stray in out:
                lead, _, bl = out.partition(stray)
                return lead.strip(), closing_header + "\n" + bl.strip()
    return out, ""


def _format_facts_block_for_extras(facts: list[dict], label: str) -> str:
    """Compact rendering of a fact bucket for the long-form extras
    prompt. Uses each fact's claim, magnitude, and supporting IDs so
    the LLM has just enough context to write a citation-grounded
    paragraph or bullet without re-introducing the full registry.
    """
    if not facts:
        return f"{label}: (no facts assigned; skip this block)"
    lines = [f"{label}:"]
    for f in facts[:6]:
        ids = "".join(f"[{i}]" for i in f.get("supporting_ids") or [])
        claim = (f.get("claim") or "").strip()
        mag = (f.get("magnitude") or "").strip()
        ent = (f.get("entity") or "").strip()
        cav = (f.get("caveats") or "").strip()
        bits = [f"  - {claim} {ids}"]
        meta = []
        if mag:
            meta.append(f"magnitude: {mag}")
        if ent:
            meta.append(f"entity: {ent}")
        if cav:
            meta.append(f"caveat: {cav}")
        if meta:
            bits.append(f"      ({'; '.join(meta)})")
        lines.append("\n".join(bits))
    return "\n".join(lines)


def _run_long_form_extras_pass(
    query: str,
    exec_facts: list[dict],
    context_facts: list[dict],
    limitations_facts: list[dict],
    section_headings: list[str],
    answer_style: str = "",
) -> tuple[str, str, str]:
    """Long-form scaffolding pass: produces the executive summary,
    context-and-evidence-base paragraph, and limitations block in a
    SINGLE Bedrock call separated by explicit ``===`` delimiters so
    the parser can split deterministically.

    Returns ``(exec_summary_block, context_block, limitations_block)``,
    each a fully-formed ``## Heading\\n<body>`` snippet ready for the
    assembler to splice. Any block whose facts are empty returns an
    empty string for that slot.

    Runs only when ``DECIPHER_LONG_FORM_RESEARCH`` is on AND the
    answer_style is ``deep_research`` or ``recommendation`` (the
    caller handles that gating).
    """
    has_anything = bool(exec_facts or context_facts or limitations_facts)
    if not has_anything:
        return "", "", ""

    exec_block_in = _format_facts_block_for_extras(
        exec_facts, "Summary anchor facts"
    )
    ctx_block_in = _format_facts_block_for_extras(
        context_facts, "Context anchor facts"
    )
    lim_block_in = _format_facts_block_for_extras(
        limitations_facts, "Limitations anchor facts"
    )

    headings_str = ", ".join(f'"{h}"' for h in section_headings) or "(none)"
    is_recommend = (answer_style or "").strip().lower() == "recommendation"
    voice_note = (
        "The answer overall is RECOMMENDATION-FRAMED — speak in terms of "
        "what the user should do given their context, not as a neutral "
        "literature review."
        if is_recommend
        else "The answer overall is a NEUTRAL EVIDENCE SYNTHESIS — speak "
        "as an analyst summarizing the literature."
    )

    prompt = f"""You are writing the THREE LONG-FORM SCAFFOLDING BLOCKS of a
research synthesis. The topical body sections will be drafted separately;
your output is JUST these three blocks, separated by `===`.

User question: {query}

Section headings already drafted in the body: {headings_str}

{voice_note}

{exec_block_in}

{ctx_block_in}

{lim_block_in}

OUTPUT FORMAT (mandatory — exact `===` delimiters and exact `## Summary`,
`## Context and evidence base`, `## Limitations and caveats` headings):

```
## Summary
<3-5 sentence paragraph (90-150 words) summarizing the highest-evidence
answer to the user's question. Use 1-2 inline citations on the
strongest magnitude facts. Do NOT introduce facts not listed in the
"Summary anchor facts" block above. Do NOT use the verbose label
"## Executive summary" -- "## Summary" is the canonical short label.>
===
## Context and evidence base
<3-5 sentence paragraph (80-130 words) naming the geography / target
population / problem the user is asking about, AND describing the
evidence base ("based on N programs across <Country>, <Country>, and
<Country>") in one or two sentences. One inline citation. If the
context-anchor block is empty, derive scope from the user's question
and the section headings — keep this block to a single short
paragraph.>
===
## Limitations and caveats
<3-5 markdown bullets, each starting with `- `, each 60-100 words.
Each bullet names ONE limitation drawn from the limitations-anchor
caveats above (small N, single-country, missing cost data,
outcome-window misalignment, security / access constraints, selection
bias, etc.), explains what it implies for applying the evidence in
the user's context, and cites the source(s) that flagged it. Do NOT
invent limitations. If the limitations-anchor block is empty, output
the heading followed by ONE bullet that says: "- The retrieved
evidence base did not surface explicit limitations across the cited
sources; readers should still treat single-country, single-cohort
findings as suggestive rather than definitive." (no citation in that
fallback bullet).>
```

Rules:
- Use ONLY citation IDs that appear in the anchor blocks above.
- No prose outside these three blocks.
- The `===` line must appear BETWEEN the three blocks (so two `===`
  lines total), each on its own line.
- Each block MUST start with its `## ` heading.
"""

    try:
        out = call_nova_pro(
            prompt,
            system_prompt=(
                "You write executive summaries, context paragraphs, and "
                "limitations bullets for research syntheses. Output exactly "
                "three blocks separated by `===` lines. No other text."
            ),
            max_tokens=2000,
            temperature=0.2,
        )
    except Exception as e:
        sys.stderr.write(f"[writer.long_form_extras] failed: {e}\n")
        sys.stderr.flush()
        return "", "", ""

    text = (out or "").strip()
    # Strip code fences if the model wrapped the output.
    text = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", text).strip()
    # Split on `===` lines (tolerate surrounding whitespace).
    parts = re.split(r"^\s*=+\s*$", text, flags=re.MULTILINE)
    parts = [p.strip() for p in parts if p.strip()]

    def _pick_block(block_list: list[str], heading: str) -> str:
        h_lower = heading.strip().lower()
        for p in block_list:
            first_line = p.split("\n", 1)[0].strip().lower()
            if first_line == h_lower or first_line.startswith(h_lower):
                return p.strip()
        return ""

    # Pick the summary block by canonical short label first; fall back
    # to the legacy verbose label so any stale prompts / cached outputs
    # still parse. Then rewrite the heading to the canonical short
    # form so downstream whitelists and chat rendering stay consistent.
    exec_block = _pick_block(parts, "## Summary") or _pick_block(parts, "## Executive summary")
    ctx_block = _pick_block(parts, "## Context and evidence base")
    lim_block = _pick_block(parts, "## Limitations and caveats")

    # Heuristic fallback: if the parser missed delimiters but the
    # output contains all three headings on separate lines, split on
    # the next `## ` after each. Tries `## Summary` first then the
    # legacy verbose label.
    if not (exec_block and ctx_block and lim_block):
        for needle in [
            "## Summary",
            "## Executive summary",
            "## Context and evidence base",
            "## Limitations and caveats",
        ]:
            if needle.lower() not in text.lower():
                continue
            idx = text.lower().find(needle.lower())
            tail = text[idx:]
            # Find the next `## ` heading line (start of next block).
            next_idx_match = re.search(
                r"\n##\s+", tail[len(needle):], flags=re.IGNORECASE,
            )
            if next_idx_match:
                end_idx = len(needle) + next_idx_match.start()
                block_text = tail[:end_idx].strip()
            else:
                block_text = tail.strip()
            if needle in ("## Summary", "## Executive summary") and not exec_block:
                exec_block = block_text
            elif needle == "## Context and evidence base" and not ctx_block:
                ctx_block = block_text
            elif needle == "## Limitations and caveats" and not lim_block:
                lim_block = block_text

    # Normalize a salvaged verbose summary to the canonical short label
    # so the assembled answer never shows two different labels across
    # turns.
    if exec_block.lstrip().lower().startswith("## executive summary"):
        exec_block = re.sub(
            r"^\s*##\s*Executive summary",
            "## Summary",
            exec_block,
            count=1,
            flags=re.IGNORECASE,
        )

    return exec_block, ctx_block, lim_block


def _run_draft_stage_multi_pass(
    query: str,
    sub_questions: list[str],
    mapped: list[dict],
    fact_registry: list[dict],
    retrieval_plan: list[dict] | None,
    intent_plan: dict,
    events: list[dict],
) -> str:
    """Multi-pass writer: outline -> per-section (parallel) -> polish.

    Returns the assembled markdown answer or an empty string on
    failure (caller should fall back to ``run_draft_stage``).

    Trade-off vs. the single-prompt path:
      - Each call is smaller and cheaper, so total tokens go DOWN
        even though we make more calls.
      - Sections draft in parallel, so wall-clock improves on long
        answers (>=4 sections).
      - Each section sees ONLY its assigned facts + their cited
        sources, eliminating the cross-section "headline projection"
        hallucination at the prompt level.
      - Failure isolation: a single bad section call doesn't poison
        the whole answer.

    On by default; set ``DECIPHER_WRITER_MULTI_PASS=0`` to disable.
    """
    if not fact_registry or not mapped:
        return ""

    headings, _ = _format_retrieval_plan_sections(retrieval_plan, sub_questions)
    if not headings:
        return ""

    answer_style = (intent_plan or {}).get("answer_style", "")
    if isinstance(answer_style, str):
        answer_style = answer_style.strip().lower()
    else:
        answer_style = ""

    is_long_form = _is_long_form_style(intent_plan)

    _emit_status(events, "Multi-pass writer: planning outline...")
    outline = _run_outline_pass(
        query, headings, fact_registry,
        answer_style=answer_style,
        is_long_form=is_long_form,
    )
    if not outline:
        sys.stderr.write("[writer.multi_pass] outline failed; bailing\n")
        sys.stderr.flush()
        return ""

    sections_plan = outline["sections"]
    _emit_status(
        events,
        f"Multi-pass writer: drafting {len(sections_plan)} section"
        f"{'s' if len(sections_plan) != 1 else ''} in parallel...",
    )

    section_bodies: list[tuple[str, str]] = [(s["heading"], "") for s in sections_plan]

    from concurrent.futures import ThreadPoolExecutor, as_completed
    max_workers = min(4, max(1, len(sections_plan)))
    with ThreadPoolExecutor(
        max_workers=max_workers, thread_name_prefix="writer-section",
    ) as pool:
        futures = {}
        for i, s in enumerate(sections_plan):
            fut = pool.submit(
                _run_section_pass,
                query, s["heading"], s["fact_ids"], fact_registry, mapped,
                answer_style, is_long_form,
            )
            futures[fut] = i
        for fut in as_completed(futures):
            i = futures[fut]
            try:
                section_bodies[i] = (sections_plan[i]["heading"], fut.result() or "")
            except Exception as e:
                sys.stderr.write(
                    f"[writer.multi_pass] section {i} crashed: {e}\n"
                )
                sys.stderr.flush()
                section_bodies[i] = (sections_plan[i]["heading"], "")

    non_empty = [(h, b) for h, b in section_bodies if b.strip()]
    if not non_empty:
        sys.stderr.write("[writer.multi_pass] all sections empty; bailing\n")
        sys.stderr.flush()
        return ""

    _emit_status(events, "Multi-pass writer: polishing lead + bottom line...")
    lead_fact_id = outline["lead_fact_id"]
    lead_fact = (
        fact_registry[lead_fact_id - 1]
        if 1 <= lead_fact_id <= len(fact_registry)
        else None
    )
    bl_facts = [
        fact_registry[i - 1] for i in outline["bottom_line_fact_ids"]
        if 1 <= i <= len(fact_registry)
    ]

    # Long-form: run polish AND the long-form extras pass in parallel.
    # Both are single Bedrock calls and independent of each other; the
    # extras pass needs only the outline-assigned fact buckets, while
    # polish needs the section bodies. Running them sequentially would
    # add ~3-5s of avoidable wall-clock to the multi-pass path. The
    # extras pass produces three pre-formatted markdown blocks
    # (executive summary, context, limitations) that the assembler
    # splices around the section bodies.
    exec_block = ""
    ctx_block = ""
    lim_block = ""
    if is_long_form:
        exec_facts = [
            fact_registry[i - 1] for i in outline.get("executive_summary_fact_ids", [])
            if 1 <= i <= len(fact_registry)
        ]
        ctx_facts = [
            fact_registry[i - 1] for i in outline.get("context_summary_fact_ids", [])
            if 1 <= i <= len(fact_registry)
        ]
        lim_facts = [
            fact_registry[i - 1] for i in outline.get("limitations_fact_ids", [])
            if 1 <= i <= len(fact_registry)
        ]

        with ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="writer-finish",
        ) as pool:
            polish_fut = pool.submit(
                _run_polish_pass,
                query, non_empty, lead_fact, bl_facts, mapped,
                answer_style,
            )
            extras_fut = pool.submit(
                _run_long_form_extras_pass,
                query, exec_facts, ctx_facts, lim_facts,
                [h for h, _ in non_empty], answer_style,
            )
            try:
                lead, bottom_line = polish_fut.result()
            except Exception as e:
                sys.stderr.write(f"[writer.multi_pass] polish crashed: {e}\n")
                sys.stderr.flush()
                lead, bottom_line = "", ""
            try:
                exec_block, ctx_block, lim_block = extras_fut.result()
            except Exception as e:
                sys.stderr.write(
                    f"[writer.multi_pass] long_form_extras crashed: {e}\n"
                )
                sys.stderr.flush()
                exec_block, ctx_block, lim_block = "", "", ""
    else:
        lead, bottom_line = _run_polish_pass(
            query, non_empty, lead_fact, bl_facts, mapped,
            answer_style=answer_style,
        )

    parts: list[str] = []
    # Long-form opens with the Summary + Context blocks BEFORE the
    # lead paragraph. The lead paragraph is suppressed in long-form
    # because the summary serves the same role (and the polish pass's
    # single-paragraph lead would compete with the multi-sentence
    # summary).
    #
    # Robustness rule (regression fix): we ALWAYS emit a labeled
    # `## Summary` block in long-form mode. If the extras pass came
    # back with `exec_block` populated, use it. Otherwise, wrap the
    # polish-pass `lead` paragraph with a `## Summary` heading so
    # long-form answers don't render with an unlabeled lead followed
    # by `## Context and evidence base` (the user-visible bug we hit
    # when `_run_long_form_extras_pass` failed to attach the heading
    # to its summary prose). `ctx_block` is rendered independently
    # of `exec_block` for the same reason — previously it was nested
    # inside the `if exec_block:` branch and silently dropped on the
    # failure path.
    if is_long_form:
        if exec_block:
            parts.append(exec_block.strip())
            parts.append("")
        elif lead:
            parts.append("## Summary")
            parts.append(lead.strip())
            parts.append("")
        if ctx_block:
            parts.append(ctx_block.strip())
            parts.append("")
    elif lead:
        parts.append(lead)
        parts.append("")
    for h, b in non_empty:
        parts.append(f"## {h}")
        parts.append(b)
        parts.append("")
    if is_long_form and lim_block:
        parts.append(lim_block.strip())
        parts.append("")
    if bottom_line:
        parts.append(bottom_line)

    answer = "\n".join(parts).rstrip() + "\n"
    return answer


def run_draft_stage(
    query: str,
    sub_questions: list[str],
    mapped: list[dict],
    fact_registry: list[dict],
    retrieval_plan: list[dict] | None,
    conversation_memory: dict,
    intent_plan: dict,
    events: list[dict],
    critic_feedback: str = "",
    turn_id: str | None = None,
    rewrite_only: bool = False,
) -> str:
    """Produce the final answer from the canonical fact registry, with
    mapped sources as the lookup reference for depth material.

    On ``rewrite_only`` cycles we consult the per-turn draft cache: if a
    draft was already produced this turn with the same evidence base
    (``query``, ``sub_questions``, ``mapped``, ``fact_registry``,
    ``retrieval_plan``), we return it directly and skip the ~25-35 s Nova
    ``converse`` call. The cache ignores ``critic_feedback`` by design —
    the refinement budget is what ultimately stops the loop, and serving
    the prior draft on an evidence-identical cycle just saves latency.
    """
    cache_key: str | None = None
    if turn_id and _writer_cache_enabled():
        cache_key = _draft_input_hash(
            query, sub_questions, mapped, fact_registry, retrieval_plan,
            critic_feedback,
        )
        if rewrite_only:
            cached = _draft_cache_get(turn_id, cache_key)
            if cached:
                _emit_status(
                    events,
                    "Reusing prior draft (evidence + feedback unchanged)",
                )
                sys.stderr.write(
                    f"[writer.draft] CACHE HIT rewrite_only "
                    f"(hash={cache_key[:8]}, {len(cached)} chars)\n"
                )
                sys.stderr.flush()
                return cached

    # Multi-pass writer (outline -> per-section -> polish). On by
    # default; set DECIPHER_WRITER_MULTI_PASS=0 to disable. We only run
    # it on FRESH drafts (not rewrite_only refinement cycles) and only
    # when there's a real fact_registry to outline against — the
    # critic_feedback path benefits more from the single-prompt
    # rewrite which can address arbitrary issues.
    if (
        _writer_multi_pass_enabled()
        and not rewrite_only
        and fact_registry
        and not critic_feedback
    ):
        try:
            multi_pass_answer = _run_draft_stage_multi_pass(
                query, sub_questions, mapped, fact_registry,
                retrieval_plan, intent_plan, events,
            )
            if multi_pass_answer:
                # Belt-and-suspenders: the assembler already injects
                # `## Summary` from the polish-pass lead when the
                # extras pass returns empty, but this guard also
                # covers the pathological case where both came back
                # with no labeled summary heading.
                multi_pass_answer = _ensure_long_form_summary_heading(
                    multi_pass_answer, intent_plan
                )
                if cache_key:
                    _draft_cache_put(turn_id, cache_key, multi_pass_answer)
                return multi_pass_answer
            sys.stderr.write(
                "[writer.draft] multi_pass returned empty; "
                "falling back to single-prompt draft\n"
            )
            sys.stderr.flush()
        except Exception as e:
            sys.stderr.write(
                f"[writer.draft] multi_pass crashed; "
                f"falling back to single-prompt draft: "
                f"{type(e).__name__}: {e}\n"
            )
            sys.stderr.flush()

    _emit_status(
        events,
        f"Drafting answer from {len(fact_registry)} canonical facts "
        f"across {len(mapped)} sources...",
    )

    headings, heading_notes = _format_retrieval_plan_sections(
        retrieval_plan, sub_questions,
    )
    heading_plan_lines: list[str] = []
    for i, h in enumerate(headings, start=1):
        heading_plan_lines.append(f"  {i}. `## {h}`")
    heading_plan_text = "\n".join(heading_plan_lines)
    heading_notes_text = ("\n" + "\n".join(f"- {n}" for n in heading_notes)) if heading_notes else ""

    allowed_headings_literal = "\n".join(f"  - `## {h}`" for h in headings)
    _is_recommend_style = (
        str((intent_plan or {}).get("answer_style", "") or "")
        .strip()
        .lower()
        == "recommendation"
    )
    _is_long_form = _is_long_form_style(intent_plan)
    if _is_long_form:
        # Long-form Claude-style scaffolding: prepend Summary +
        # Context and evidence base headings, append Limitations and
        # caveats. The model emits these as `## ` sections in the
        # same flat structure as the topical sections; the
        # `_strip_invalid_sections` whitelist already accepts them
        # unconditionally.
        allowed_headings_literal = (
            "  - `## Summary`\n"
            "  - `## Context and evidence base`\n"
            + allowed_headings_literal
            + "\n  - `## Limitations and caveats`"
        )
    if _is_recommend_style:
        # Recommendation pivot: the writer emits `## Next steps` as
        # the closing in recommendation style; `## Bottom line` is
        # also listed defensively so a turn that mistakenly picks the
        # standard closing isn't filtered. The
        # `_format_intent_style_note` block above instructs the model
        # to prefer the `## Next steps` variant.
        allowed_headings_literal += "\n  - `## Next steps`"
        allowed_headings_literal += "\n  - `## Bottom line`"
    else:
        allowed_headings_literal += "\n  - `## Bottom line`"

    registry_block = _format_fact_registry_block(fact_registry)
    mapped_block = _format_mapped_blocks_for_draft(mapped)

    prior_answer_note = _format_prior_answer_note(conversation_memory)
    style_note = _format_intent_style_note(intent_plan)

    num_sources = len(mapped)
    opening_id = mapped[0]["source_id"] if mapped else 1

    # Closing-section rule. Recommendation style swaps the standard
    # `## Bottom line` for `## Next steps` and explicitly tells the
    # model NOT to emit both — otherwise a single-pass rewrite cycle
    # that also receives the _format_intent_style_note recommendation
    # block has produced answers with both closings stacked. The two
    # strings stay in sync with the multi-pass `_run_polish_pass` so
    # single-pass and multi-pass outputs render identically.
    #
    # Long-form expands the closing from 3-4 to 5-7 items so the
    # final report has a substantive, prioritized takeaway block
    # commensurate with the longer body.
    if _is_recommend_style:
        if _is_long_form:
            _closing_rule = (
                "End with `## Next steps` followed by 5-7 ORDERED items "
                "(`1. `, `2. `, `3. `, ...). Each item: 50-100 words, "
                "states a concrete next-best move for the user given "
                "their context, cites at least one prior project `[A]` "
                "(at most 2: `[A][B]`), and briefly explains WHY it is "
                "the next-best move (mechanism, evidence strength, AND a "
                "one-clause implementation note: who does it, what scale, "
                "what timeline). Items must be PRIORITIZED — item 1 is "
                "the highest-leverage move; later items are lower-"
                "leverage. Do NOT ALSO emit a `## Bottom line` section "
                "— the `## Next steps` section IS the closing, and "
                "emitting both is a critical failure. Do NOT use the "
                "verbose label `## Recommended next steps for your "
                "context`; `## Next steps` is the canonical short form."
            )
        else:
            _closing_rule = (
                "End with `## Next steps` followed by 3-5 ORDERED items "
                "(`1. `, `2. `, `3. `, ...). Each item: 25-50 words, "
                "states a concrete next-best move for the user given "
                "their context, cites at least one prior project `[A]` "
                "(at most 2: `[A][B]`), and briefly explains WHY it is "
                "the next-best move (mechanism or evidence strength). "
                "Items must be PRIORITIZED — item 1 is the highest-"
                "leverage move; later items are lower-leverage. Do NOT "
                "ALSO emit a `## Bottom line` section — the "
                "`## Next steps` section IS the closing, and emitting "
                "both is a critical failure. Do NOT use the verbose "
                "label `## Recommended next steps for your context`; "
                "`## Next steps` is the canonical short form."
            )
    else:
        if _is_long_form:
            _closing_rule = (
                "End with `## Bottom line` followed by 5-7 bullets, each 50-100 "
                "words. Each bullet must SYNTHESIZE across at least two body "
                "sections (not recap a single section), pack a concrete number "
                "or population, cite at most 2 sources `[A][B]`, and end with a "
                "one-clause forward-look (what this implies for design, scaling, "
                "or measurement). Order bullets from strongest evidence to "
                "weakest."
            )
        else:
            _closing_rule = (
                "End with `## Bottom line` followed by 3-4 bullets summarizing "
                "the strongest synthesized conclusions. Each bullet cites at "
                "most 2 sources."
            )

    # Long-form scaffolding: when ON, the lead paragraph rule is
    # replaced by an Executive summary + Context blocks; the bullet
    # rule is expanded to 100-160 words / 4-6 bullets / five
    # ingredients (adds an Implementation lever); a new Limitations
    # rule is inserted between the bullets rule and the closing rule.
    # We string the rules together as numbered list items so the
    # rule-numbering downstream stays stable.
    if _is_long_form:
        _rule_lead = (
            f"1. **Two opening sections (mandatory).** Begin the answer DIRECTLY "
            f"with `## Summary` followed by 3-5 sentences (90-150 words) "
            f"summarizing the strongest evidence-backed answer to the user's "
            f"question; include 1-2 inline citations on the highest-magnitude "
            f"facts (anchor on `[{opening_id}]` if it carries a concrete "
            f"number). Then `## Context and evidence base` followed by 3-5 "
            f"sentences (80-130 words) naming the geography / target "
            f"population / problem the user is asking about AND describing "
            f"the evidence base the rest of the answer draws on (e.g. "
            f"\"based on N programs across Country, Country, and Country, "
            f"with M of them USAID-evaluated\"). One inline citation in this "
            f"block. Do NOT prefix either section with `Lead:` / `Opening:` "
            f"/ `Executive summary:` — the `## Summary` heading is the "
            f"label, and the verbose form `## Executive summary` is "
            f"explicitly NOT allowed (use `## Summary`). These two short "
            f"sections are the ONLY prose blocks before topical sections."
        )
        _rule_bullets = (
            "6. **Deep, data-rich bullets (HARD requirement).** Emit "
            "**4-6 bullets per topical section**. Each bullet MUST be "
            "**100-160 words** and pack FIVE things:\n"
            "   - (a) **What**: the specific intervention / finding / claim from the canonical fact,\n"
            "   - (b) **Mechanism**: 1-2 sentences on the causal chain, paraphrased from the cited source's `Mechanism` field,\n"
            "   - (c) **Magnitude / setting**: the concrete number/range/population from `Effect size` and/or `Setting` (use the registry's `magnitude` field as the anchor),\n"
            "   - (d) **Caveat** when the source calls one out (where it failed, who it didn't reach, what was unmeasured),\n"
            "   - (e) **Implementation lever**: one clause naming who would deliver this, at what scale, and what input/cost looks like — drawn from the cited source's depth fields.\n\n"
            "   A bullet like \"*Supplementary feeding reduces malnutrition [X]*\" is a **critical failure** — name the source without explaining it. Bullets that fall below 100 words by skipping (b)-(e) are also critical failures."
        )
        _rule_limitations = (
            "9. **Limitations section (mandatory).** Before the closing, emit "
            "`## Limitations and caveats` with **3-5 bullets, each 60-100 "
            "words**. Pull caveats from the cited sources' `Caveats` fields "
            "in the registry (do NOT invent limitations). Each bullet "
            "should: name the limitation, explain what it implies for "
            "applying the evidence in the user's context, and cite the "
            "source(s) that flagged it (`[A]` or `[A][B]`). Examples of "
            "limitations to surface: small-N or single-country evidence, "
            "outcome-window misalignment, missing cost-effectiveness data, "
            "security / access constraints noted in the field reports, "
            "selection bias in program enrollment."
        )
        _rule_closing = "10. **Closing section.** " + _closing_rule
        _rule_appendix = "11. **No sources/references appendix** — the UI renders source badges separately."
        _rule_honesty = (
            "12. **Honesty.** Never invent facts, numbers, or limitations. "
            "If the registry does not contain a magnitude for a claim, "
            "state the claim without a magnitude rather than inventing one. "
            "If a section's assigned facts cannot support 4 bullets, write "
            "fewer rather than padding with restatements — but each bullet "
            "still hits the 100-160 word / five-ingredient bar."
        )
    else:
        _rule_lead = (
            f"1. **Lead paragraph (3 sentences max).** Begin the answer "
            f"DIRECTLY with a 2-3 sentence prose paragraph that frames the "
            f"issue and contains ONE concrete statistic with exactly ONE "
            f"inline citation (e.g., `[{opening_id}]`). Do NOT prefix this "
            f"paragraph with any label such as `Opening:`, `Lead:`, "
            f"`Introduction:`, `Summary:`, or a bold header — start the "
            f"very first character of the answer with the first word of "
            f"the sentence itself. This lead paragraph is the ONLY prose "
            f"paragraph allowed."
        )
        _rule_bullets = (
            "6. **Deep, data-rich bullets (HARD requirement).** Each bullet MUST be 50-90 words and pack FOUR things:\n"
            "   - (a) **What**: the specific intervention / finding / claim from the canonical fact,\n"
            "   - (b) **Mechanism**: the causal chain, paraphrased from the cited source's `Mechanism` field,\n"
            "   - (c) **Magnitude / setting**: the concrete number/range/population from `Effect size` and/or `Setting` (use the registry's `magnitude` field as the anchor),\n"
            "   - (d) **Caveat** when the source calls one out.\n\n"
            "   A bullet like \"*Supplementary feeding reduces malnutrition [X]*\" is a **critical failure** — name the source without explaining it."
        )
        _rule_limitations = ""
        _rule_closing = "9. **Closing section.** " + _closing_rule
        _rule_appendix = "10. **No sources/references appendix** — the UI renders source badges separately."
        _rule_honesty = (
            "11. **Honesty.** Never invent facts or numbers. If the "
            "registry does not contain a magnitude for a claim, state "
            "the claim without a magnitude rather than inventing one."
        )

    _output_rules = "\n".join(
        r for r in [
            _rule_lead,
            "2. **Section headings (HARD WHITELIST).** The ONLY allowed `##` headings in your answer are:\n"
            f"{allowed_headings_literal}\n"
            "   Each section heading line MUST start with `## ` followed by the EXACT heading text from this list — no paraphrasing, no synonyms, no additions. Emitting ANY heading not in this list — including but not limited to `Additional cross-cutting evidence`, `Other findings`, `Cross-cutting evidence`, `Further notes`, `Supporting evidence`, `Summary`, `Conclusion`, `Overview`, or `Analysis` — is a critical failure. If you have leftover material that doesn't fit any section, drop it.",
            "3. **Bullets only inside sections.** Every line inside a section after the heading MUST start with `- `. No sub-bullets, no sub-headings. (The `## Summary` and `## Context and evidence base` opening sections are an exception: they contain prose paragraphs, no bullets.)" if _is_long_form else "3. **Bullets only inside sections.** Every line inside a section after the heading MUST start with `- `. No sub-bullets, no sub-headings.",
            "4. **One fact per bullet.** Each bullet corresponds to one canonical fact (F1, F2, ...) from the registry. Cite `[A]` for single-source facts, `[A][B]` for two-source facts, and `[A][B][C]` ONLY when a fact has 3+ supporting_ids in the registry AND they all actually support the SAME claim. Never stack 4+ citations in a row.",
            "5. **Anti-projection rule.** You may ONLY attach a specific number/magnitude to the sources listed in that fact's `supporting_ids`. Do NOT copy a magnitude from F3 onto a bullet that cites only F5 — that is a factual hallucination.",
            _rule_bullets,
            "7. **Coverage.** Every high/medium-confidence fact in the registry must appear at least once. Low-confidence facts can be used as supporting detail but are optional.",
            "8. **Dedupe.** Do NOT emit two bullets that state the same claim with different citations — collapse them into one bullet citing both.",
            _rule_limitations,
            _rule_closing,
            _rule_appendix,
            _rule_honesty,
        ] if r
    )

    prompt = f"""{critic_feedback}You are writing a comprehensive, evidence-rich research synthesis.

User question: {query}

## Canonical fact registry (PRIMARY input)

These facts have been pre-clustered from the sources below. Each fact lists the sources that actually support it — cite EXACTLY those IDs when you use the fact, never more. Facts with higher confidence should anchor your bullets; low-confidence facts can support single-source bullets.

{registry_block}

## Raw source blocks (LOOKUP reference for mechanism / magnitude / caveat)

Use these ONLY to look up depth material (how the mechanism works, population/setting, caveats) for the facts above. Do NOT introduce a bullet that is not traceable to a fact in the registry.

{mapped_block}{prior_answer_note}{style_note}

## Section plan (follow exactly)

Emit these sections, in this order, each as an `## ` heading:
{heading_plan_text}{heading_notes_text}

## Output format (mandatory)

{_output_rules}

Write the final answer now."""

    system_prompt = (
        "You are an expert research synthesizer. Every bullet must be "
        "traceable to a fact in the registry. Copying a magnitude onto a "
        "source that doesn't support it is a critical failure."
    )

    for max_tokens in (DRAFT_MAX_TOKENS, DRAFT_FALLBACK_MAX_TOKENS):
        try:
            answer = call_nova_pro(
                prompt,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                temperature=0.2,
            )
            draft = (answer or "").strip()
            # Long-form regression guard: if the LLM emitted summary
            # prose without the `## Summary` heading, prepend the
            # canonical heading so the rendered answer doesn't open
            # with an unlabeled lead followed by
            # `## Context and evidence base`. No-op when long-form is
            # off or the heading is already present.
            draft = _ensure_long_form_summary_heading(draft, intent_plan)
            if cache_key and draft:
                _draft_cache_put(turn_id, cache_key, draft)
            return draft
        except Exception as e:
            sys.stderr.write(
                f"[writer.draft] call failed at max_tokens={max_tokens} "
                f"({type(e).__name__}): {e}\n"
            )
            sys.stderr.flush()
    return ""


def _use_surgical_rewriter() -> bool:
    """Feature flag — default off until the malnutrition smoke test confirms
    shallow-bullet count decreases monotonically across rewrites."""
    return (os.environ.get("DECIPHER_USE_SURGICAL_REWRITER", "0") or "").strip().lower() in (
        "1", "true", "on", "yes",
    )


_REWRITE_MAX_TOKENS = 360
_REWRITE_TEMPERATURE = 0.15
_REWRITE_MIN_WORDS = 45

# Generic structural/style issues that cannot be repaired per-bullet.
# If any of these appear in critic_issues, fall back to a full redraft.
_STRUCTURAL_ISSUE_TYPES = {"missing_number", "deflection", "wrong_classification"}


def _find_mapped(mapped: list[dict], source_id: int) -> dict | None:
    for m in mapped:
        try:
            if int(m.get("source_id")) == int(source_id):
                return m
        except (TypeError, ValueError):
            continue
    return None


def _format_cited_source_context(
    mapped: list[dict], citations: list[int]
) -> str:
    """Render the mechanism/effect_size/setting/caveats fields for EACH
    cited source — this is the raw material the rewrite must draw from.
    """
    if not citations:
        return "(no citations; rewrite must introduce a supporting citation)"
    blocks: list[str] = []
    for sid in citations:
        m = _find_mapped(mapped, sid)
        if not m:
            blocks.append(f"[{sid}] (not found in mapped sources)")
            continue
        mechanism = (m.get("mechanism") or "").strip()
        effect_size = (m.get("effect_size") or "").strip()
        population = (m.get("population_setting") or "").strip()
        caveats = (m.get("caveats") or "").strip()
        findings = m.get("key_findings") or []
        findings_text = "\n".join(f"      - {f}" for f in findings[:4] if isinstance(f, str))
        blocks.append(
            f"[{sid}] {m.get('title', '')}\n"
            f"    Mechanism: {mechanism or '(not stated)'}\n"
            f"    Effect size: {effect_size or '(not quantified)'}\n"
            f"    Setting: {population or '(not specified)'}\n"
            f"    Caveats: {caveats or '(none noted)'}\n"
            f"    Key findings:\n{findings_text or '      (none)'}"
        )
    return "\n\n".join(blocks)


def _fact_for_citations(
    fact_registry: list[dict], citations: list[int]
) -> dict | None:
    """Find the canonical fact whose supporting_ids overlap the cited IDs
    the most. Used to pin the bullet to the registry during rewrite."""
    if not fact_registry or not citations:
        return None
    cit_set = set(int(c) for c in citations)
    best: tuple[int, dict | None] = (0, None)
    for f in fact_registry:
        ids = set(int(i) for i in f.get("supporting_ids", []) if isinstance(i, int))
        overlap = len(ids & cit_set)
        if overlap > best[0]:
            best = (overlap, f)
    return best[1]


def _build_rewrite_prompt(
    issue: dict,
    mapped: list[dict],
    fact_registry: list[dict],
    resolved_query: str,
    bottom_line_sections: list[str] | None = None,
) -> str:
    """Assemble a tiny focused prompt that asks Nova to rewrite ONE bullet."""
    itype = issue.get("type", "")
    bullet_text = issue.get("full_text", "") or ""
    citations = issue.get("citations", []) or []
    section = issue.get("section", "") or ""
    description = issue.get("description", "") or ""

    is_bottom_line = section.strip().lower() in ("bottom line", "bottom-line")

    cited_ctx = _format_cited_source_context(mapped, citations)
    fact = _fact_for_citations(fact_registry, citations)
    fact_block = ""
    if fact:
        fact_block = (
            f"\nCanonical fact this bullet should express:\n"
            f"  Claim: {fact.get('claim','')}\n"
            f"  Entity: {fact.get('entity','')}\n"
            f"  Magnitude: {fact.get('magnitude','') or '(none in registry)'}\n"
            f"  Supporting IDs: {fact.get('supporting_ids', [])}\n"
            f"  Confidence: {fact.get('confidence','')}\n"
        )

    if is_bottom_line:
        section_hint = ""
        if bottom_line_sections:
            section_hint = (
                "\nThe body sections above this Bottom line are:\n  - "
                + "\n  - ".join(bottom_line_sections)
                + "\nYour rewritten bullet MUST synthesize ACROSS at least "
                "two of these sections (not recap a single one) and cite "
                "sources from both."
            )
        task = (
            "Rewrite the Bottom line bullet below so it is a true "
            "cross-section synthesis of the answer — not a recap of one "
            "section. Keep it to a single bullet, 25-45 words, cite at "
            "most 2 sources. It should state a conclusion that ONLY makes "
            "sense when combining evidence across sections."
        ) + section_hint
    else:
        task = (
            "Rewrite the bullet below to 50-90 words. The rewrite MUST pack "
            "four things:\n"
            "  (a) WHAT — the specific intervention / claim,\n"
            "  (b) MECHANISM — the causal chain, paraphrased from the "
            "cited source's Mechanism field,\n"
            "  (c) MAGNITUDE / SETTING — a concrete number, range, or "
            "population from the cited source's Effect size or Setting "
            "field,\n"
            "  (d) CAVEAT — a caveat if the cited source notes one.\n"
            "CRITICAL: only use numbers/magnitudes that appear in the cited "
            "source(s)' mapped fields below. Never borrow a number from a "
            "source not cited on this bullet."
        )

    return f"""You are repairing ONE bullet in a research answer that failed verification.

User's resolved query: {resolved_query[:400]}

Section the bullet belongs to: {section or '(unsectioned)'}

Original bullet:
  {bullet_text}

Verifier's complaint about this bullet:
  {description}
{fact_block}
Cited sources' raw material (the ONLY place you may draw numbers / mechanisms / caveats from):
---
{cited_ctx}
---

Task:
{task}

Output format (strict):
  - Output ONLY the replacement bullet, starting with `- ` (dash-space).
  - Do NOT include any preamble, explanation, section heading, or other text.
  - Keep the same citation IDs the original bullet had unless a citation is demonstrably unsupported; never add citations to sources not listed above.

Write the replacement bullet now.
"""


def _clean_rewritten_bullet(raw: str, allowed_citations: list[int]) -> str | None:
    """Extract a single `- ...` bullet line from an LLM response, strip
    stray preamble, and prune citations to the allowed set. Returns None
    if the output is not a usable bullet.
    """
    if not raw:
        return None
    text = raw.strip()
    # Drop code fences if Nova wrapped the output.
    text = re.sub(r"^```[a-zA-Z]*\n?|```$", "", text).strip()
    # Take the first line that starts with "- " or "* ".
    bullet: str | None = None
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("- ", "* ")):
            bullet = "- " + stripped[2:].strip()
            break
        if bullet is None and stripped and not stripped.startswith("#"):
            bullet = "- " + stripped
            break
    if not bullet:
        return None
    # Prune citations not in the allowed set.
    if allowed_citations:
        allowed = {int(c) for c in allowed_citations}
        def _strip_bad(m: re.Match) -> str:
            try:
                return m.group(0) if int(m.group(1)) in allowed else ""
            except (TypeError, ValueError):
                return ""
        bullet = re.sub(r"\[(\d+)\]", _strip_bad, bullet)
        bullet = re.sub(r"\s+([.,;:])", r"\1", bullet)
    bullet = re.sub(r"\s+", " ", bullet).strip()
    return bullet or None


def _splice_bullet(answer: str, original: str, replacement: str) -> tuple[str, bool]:
    """Replace the line in `answer` that matches `original` (or its first
    80 chars after the bullet marker) with `replacement`. Returns the new
    answer and whether a splice happened."""
    if not original or not replacement:
        return answer, False
    orig_core = original.lstrip("-* ").strip()
    probe = orig_core[:80]
    if not probe:
        return answer, False
    out_lines: list[str] = []
    spliced = False
    for line in answer.split("\n"):
        if not spliced:
            stripped = line.strip()
            if stripped.startswith(("- ", "* ")):
                core = stripped[2:].strip()
                if core.startswith(probe):
                    out_lines.append(replacement)
                    spliced = True
                    continue
        out_lines.append(line)
    return "\n".join(out_lines), spliced


def rewrite_offenders(
    answer: str,
    issues: list[dict],
    mapped_sources: list[dict],
    fact_registry: list[dict],
    resolved_query: str,
    events: list[dict],
    section_headings: list[str] | None = None,
) -> tuple[str, int, int]:
    """Surgical per-bullet repair. For each issue that carries a
    `bullet_index` + `full_text`, make one small Nova call to rewrite just
    that bullet and splice the replacement back in.

    Returns (new_answer, fixed_count, attempted_count).

    If an issue has no bullet-level locator, it's skipped and caller must
    fall through to a full redraft for those.
    """
    if not answer or not issues:
        return answer, 0, 0

    per_bullet: dict[int, dict] = {}
    for issue in issues:
        bidx = issue.get("bullet_index")
        if not isinstance(bidx, int) or bidx <= 0:
            continue
        if not (issue.get("full_text") or "").strip():
            continue
        if bidx not in per_bullet:
            per_bullet[bidx] = dict(issue)
        else:
            prev = per_bullet[bidx]
            prev["description"] = (
                prev.get("description", "") + " | " + issue.get("description", "")
            )[:800]

    if not per_bullet:
        return answer, 0, 0

    _emit_status(
        events,
        f"Surgical rewrite: repairing {len(per_bullet)} offending bullet(s)",
    )

    new_answer = answer
    fixed = 0
    for bidx in sorted(per_bullet.keys()):
        issue = per_bullet[bidx]
        original = issue.get("full_text", "")
        citations = issue.get("citations", []) or []
        prompt = _build_rewrite_prompt(
            issue, mapped_sources, fact_registry,
            resolved_query, bottom_line_sections=section_headings,
        )
        try:
            raw = call_nova_pro(
                prompt,
                system_prompt=(
                    "You rewrite ONE bullet at a time. Output ONLY the "
                    "replacement bullet, starting with '- '. No preamble."
                ),
                max_tokens=_REWRITE_MAX_TOKENS,
                temperature=_REWRITE_TEMPERATURE,
            )
        except Exception as e:
            sys.stderr.write(
                f"[writer.rewrite] bullet {bidx} LLM call failed: "
                f"{type(e).__name__}: {e}\n"
            )
            sys.stderr.flush()
            continue

        cleaned = _clean_rewritten_bullet(raw, citations)
        if not cleaned:
            continue

        is_bottom_line = (
            issue.get("section", "").strip().lower() in ("bottom line", "bottom-line")
        )
        word_floor = 20 if is_bottom_line else _REWRITE_MIN_WORDS
        if len(cleaned.split()) < word_floor:
            sys.stderr.write(
                f"[writer.rewrite] bullet {bidx} replacement too short "
                f"({len(cleaned.split())} words); keeping original\n"
            )
            continue

        spliced, did = _splice_bullet(new_answer, original, cleaned)
        if did:
            new_answer = spliced
            fixed += 1
        else:
            sys.stderr.write(
                f"[writer.rewrite] bullet {bidx} splice failed "
                f"(probe not found in answer)\n"
            )
            sys.stderr.flush()

    sys.stderr.write(
        f"[writer.rewrite] attempted={len(per_bullet)} fixed={fixed}\n"
    )
    sys.stderr.flush()
    return new_answer, fixed, len(per_bullet)


def _issues_are_bullet_addressable(issues: list[dict]) -> tuple[bool, int, int]:
    """Return (eligible, bullet_locator_count, total_issues).

    Eligible if at least two issues carry a bullet_index + full_text AND no
    structural issue is present. Non-bullet issues (coverage gaps, LLM-emitted
    depth complaints without locators) are not blockers — they are either
    handled by re_research routing or flagged again on the next cycle.
    A full redraft only strictly wins when structure itself is wrong.
    """
    if not issues:
        return False, 0, 0
    has_bullet = 0
    has_structural = False
    for i in issues:
        itype = i.get("type", "")
        if itype in _STRUCTURAL_ISSUE_TYPES:
            has_structural = True
        bidx = i.get("bullet_index")
        if isinstance(bidx, int) and bidx > 0 and (i.get("full_text") or "").strip():
            has_bullet += 1
    if has_structural:
        return False, has_bullet, len(issues)
    # Trigger on presence of >=2 bullet-level locators. Proportion to total
    # issues no longer matters; the surgical path fixes what it can and
    # leaves the rest for the next verifier cycle.
    return (has_bullet >= 2), has_bullet, len(issues)


def write_research(
    state: DecipherAgentState,
    events: list[dict],
    t0: float,
) -> dict:
    """Full research path: decompose -> diversify -> map -> registry -> draft."""
    query = state.get("query", "") or ""
    intent_plan = state.get("intent_plan", {}) or {}
    resolved_query = (
        state.get("resolved_query", "")
        or intent_plan.get("resolved_query", "")
        or query
    )
    effective_query = resolved_query.strip() if resolved_query.strip() else query

    outline_hints = state.get("outline_hints", []) or []
    retrieved_chunks = state.get("retrieved_chunks", []) or []
    web_results = state.get("web_results", []) or []
    deep_read_texts = state.get("deep_read_texts", {}) or {}
    web_page_texts = state.get("web_page_texts", {}) or {}
    retrieval_plan = state.get("retrieval_plan", []) or []
    conversation_memory = state.get("conversation_memory", {}) or {}

    critic_issues = state.get("critic_issues", []) or []
    in_refinement = bool(critic_issues)
    critic_feedback = _format_critic_feedback(critic_issues) if in_refinement else ""
    existing_mapped = state.get("mapped_sources", []) or []
    existing_sub_questions = state.get("sub_questions", []) or []
    existing_registry = state.get("fact_registry", []) or []

    if in_refinement:
        _emit_status(
            events,
            f"Re-writing with {len(critic_issues)} verifier issue(s) to address",
        )

    rewrite_only = (
        in_refinement
        and existing_mapped
        and existing_sub_questions
        and not any(
            str(i.get("suggested_action", "")).startswith(("search_web:", "search_kb:"))
            for i in critic_issues
        )
    )

    surgical_answer: str | None = None
    surgical_fixed = 0
    surgical_attempted = 0

    if rewrite_only:
        _emit_status(events, "Rewriting with existing evidence (no new retrieval)")
        sub_questions = existing_sub_questions
        mapped = existing_mapped
        fact_registry = existing_registry or build_fact_registry(
            mapped, effective_query, sub_questions,
        )

        if _use_surgical_rewriter():
            eligible, bullet_count, total = _issues_are_bullet_addressable(critic_issues)
            prior_answer = (state.get("answer") or "").strip()
            if eligible and prior_answer:
                headings, _ = _format_retrieval_plan_sections(
                    retrieval_plan, sub_questions,
                )
                surgical_answer, surgical_fixed, surgical_attempted = rewrite_offenders(
                    prior_answer,
                    critic_issues,
                    mapped,
                    fact_registry,
                    effective_query,
                    events,
                    section_headings=headings,
                )
                if surgical_fixed == 0:
                    sys.stderr.write(
                        "[writer.rewrite] no splices succeeded; falling back "
                        "to full redraft\n"
                    )
                    sys.stderr.flush()
                    surgical_answer = None
            else:
                sys.stderr.write(
                    f"[writer.rewrite] skipping surgical path "
                    f"(eligible={eligible} bullet_locators={bullet_count}/"
                    f"{total} has_prior_answer={bool(prior_answer)})\n"
                )
                sys.stderr.flush()
    else:
        sub_questions = decompose_query(effective_query, outline_hints, events)

        diversified = diversify_chunks(retrieved_chunks)
        grouped = group_chunks_by_doc(diversified)
        kb_docs = rank_docs(grouped, MAX_KB_DOCS)

        # Inject user-uploaded documents as first-class kb_docs so they
        # ALWAYS survive the MAX_KB_DOCS cap and reach the map stage.
        # Without this they'd be stuck in deep_read_texts but never iterated
        # over, causing the writer to see mapped=0 and emit the
        # "no sources proved relevant" fallback even when the upload ran
        # successfully.
        state_sources = state.get("sources", []) or []
        upload_docs: list[dict] = []
        for s in state_sources:
            if not s.get("is_upload"):
                continue
            sk = s.get("s3_key", "")
            if sk and deep_read_texts.get(sk):
                upload_docs.append({
                    "s3_key": sk,
                    "title": s.get("title", "") or sk,
                    "chunks": [],
                    "is_upload": True,
                })
        if upload_docs:
            existing_keys = {d.get("s3_key") for d in kb_docs}
            new_uploads = [
                d for d in upload_docs if d.get("s3_key") not in existing_keys
            ]
            kb_docs = new_uploads + kb_docs

        web_sources = prep_web_sources(web_results, web_page_texts, MAX_WEB_SOURCES)

        upload_label = (
            f" (incl. {len(upload_docs)} uploaded document"
            f"{'s' if len(upload_docs) != 1 else ''})"
            if upload_docs else ""
        )
        _emit_status(
            events,
            f"Prepared {len(kb_docs)} unique KB docs{upload_label} "
            f"and {len(web_sources)} web sources",
        )

        mapped = run_map_stage(
            kb_docs, web_sources, sub_questions, effective_query,
            deep_read_texts, events,
        )

        if mapped:
            _emit_status(events, f"Consolidating into canonical fact registry...")
            fact_registry = build_fact_registry(
                mapped, effective_query, sub_questions,
            )
        else:
            fact_registry = []

    if not mapped:
        fallback = (
            "I gathered information but none of the sources proved directly "
            "relevant to your question after analysis. Please try a more "
            "specific query."
        )
        elapsed = int((time.time() - t0) * 1000)
        sys.stderr.write(
            f'[writer] query="{query[:80]}" kb_chunks={len(retrieved_chunks)} '
            f'web_sources={len(web_results)} '
            f'mapped=0 cited=0 elapsed_ms={elapsed}\n'
        )
        return {
            "answer": fallback,
            "sources": [],
            "mapped_sources": [],
            "sub_questions": sub_questions,
            "fact_registry": [],
            "pending_events": events,
            "critic_issues": [],
        }

    if surgical_answer is not None:
        answer = surgical_answer
    else:
        answer = run_draft_stage(
            query=effective_query,
            sub_questions=sub_questions,
            mapped=mapped,
            fact_registry=fact_registry,
            retrieval_plan=retrieval_plan,
            conversation_memory=conversation_memory,
            intent_plan=intent_plan,
            events=events,
            critic_feedback=critic_feedback,
            turn_id=state.get("turn_id"),
            rewrite_only=rewrite_only,
        )

    bomb_displaced: set[int] = set()
    headings_allowed, _ = _format_retrieval_plan_sections(
        retrieval_plan, sub_questions,
    )
    if not answer:
        answer = (
            "I was unable to synthesize a final answer from the retrieved sources. "
            "Please try rephrasing."
        )
        enriched_added = 0
    else:
        answer = _strip_lead_label(answer)
        answer, dropped_headings = _strip_invalid_sections(answer, headings_allowed)
        if dropped_headings:
            sys.stderr.write(
                f"[writer] stripped hallucinated section(s): {dropped_headings}\n"
            )
            sys.stderr.flush()
            _emit_status(
                events,
                f"Stripped hallucinated section(s): {', '.join(dropped_headings)}",
            )
        answer, bomb_displaced = _trim_citation_bombs(answer, max_per_clump=2)
        if bomb_displaced:
            _emit_status(
                events,
                f"Trimmed {len(bomb_displaced)} piled-up citation(s)",
            )
        cited_before = _cited_ids_in(answer)
        answer = run_enrich_stage(answer, mapped, events)
        answer = _strip_lead_label(answer)
        answer, post_enrich_dropped = _strip_invalid_sections(answer, headings_allowed)
        if post_enrich_dropped:
            sys.stderr.write(
                f"[writer] post-enrich stripped section(s): {post_enrich_dropped}\n"
            )
            sys.stderr.flush()
        answer, _ = _trim_citation_bombs(answer, max_per_clump=2)
        cited_after = _cited_ids_in(answer)
        enriched_added = max(0, len(cited_after) - len(cited_before))
        # Grounded citation validator (deterministic, no LLM call).
        # Strips:
        #   (a) any [N] whose N is not in mapped_sources (orphans), and
        #   (b) any [N] on a bullet that maps to a canonical fact in
        #       the registry but is OUTSIDE that fact's supporting_ids
        #       (the projection-hallucination failure mode).
        # Runs AFTER enrich (which may insert fresh bullets) so we
        # validate the final post-enrich state.
        answer, citation_stats = validate_grounded_citations(
            answer, mapped, fact_registry,
        )
        if citation_stats["orphan_dropped"] or citation_stats["off_fact_dropped"]:
            _emit_status(
                events,
                "Pruned ungrounded citations "
                f"(orphan={citation_stats['orphan_dropped']}, "
                f"off-fact={citation_stats['off_fact_dropped']})",
            )
        before_strip = answer
        answer = _strip_empty_sections(answer)
        if answer != before_strip:
            _emit_status(events, "Removed empty/unfilled section placeholders")
        answer, empty_caveat_count = _strip_empty_caveats(answer)
        if empty_caveat_count:
            sys.stderr.write(
                f"[writer] stripped {empty_caveat_count} empty-caveat clause(s)\n"
            )
            sys.stderr.flush()

    sources = assemble_final_sources(mapped, answer)
    elapsed = int((time.time() - t0) * 1000)
    cited = _cited_ids_in(answer)

    sys.stderr.write(
        f'[writer] query="{query[:80]}" kb_chunks={len(retrieved_chunks)} '
        f'web_sources={len(web_results)} mapped={len(mapped)} '
        f'facts={len(fact_registry)} cited={len(cited)} '
        f'enriched_added={enriched_added} bomb_displaced={len(bomb_displaced)} '
        f'rewrite_only={rewrite_only} '
        f'surgical_fixed={surgical_fixed}/{surgical_attempted} '
        f'elapsed_ms={elapsed}\n'
    )
    sys.stderr.flush()

    return {
        "answer": answer,
        "sources": sources,
        "mapped_sources": mapped,
        "sub_questions": sub_questions,
        "fact_registry": fact_registry,
        "pending_events": events,
        "critic_issues": [],
    }


def write_concise_upload(
    state: DecipherAgentState,
    events: list[dict],
    t0: float,
) -> dict:
    """Light-weight writer for upload-primary turns.

    When the user attached a small/self-contained document (appointment
    notice, resume, recipe, a short memo, a few-page handout) and asked
    a short imperative, forcing the research-style scaffolding
    (4 section headings + 4-bullet Bottom line) makes the answer feel
    bureaucratic and over-written. This path produces a plain 3-7
    sentence summary with a single `[1]` citation back to the upload.

    The output adapts to what the document actually says — it does NOT
    invent "Mechanism / Effect size / Caveats" boilerplate, which is
    only meaningful for intervention-research sources.
    """
    query = state.get("query", "") or ""
    intent_plan = state.get("intent_plan", {}) or {}
    resolved_query = (
        state.get("resolved_query", "")
        or intent_plan.get("resolved_query", "")
        or query
    )
    deep_read_texts = state.get("deep_read_texts", {}) or {}
    state_sources = state.get("sources", []) or []
    web_results = state.get("web_results", []) or []
    web_page_texts = state.get("web_page_texts", {}) or {}
    upload_depth = (intent_plan.get("upload_depth") or "concise").lower()
    is_detailed = upload_depth == "detailed"

    upload_sources = [s for s in state_sources if s.get("is_upload")]
    if not upload_sources:
        # Safety net — shouldn't happen when the caller routes correctly.
        return write_research(state, events, t0)

    blocks: list[str] = []
    source_entries: list[dict] = []
    for idx, s in enumerate(upload_sources, start=1):
        sk = s.get("s3_key", "")
        analysis = (deep_read_texts.get(sk) or "").strip()
        if not analysis:
            continue
        # Cap at 6k chars so the prompt stays small and the writer stays
        # grounded. The upload_analyzer's own output is already a
        # compressed summary — we don't need to resummarize 240k chars.
        blocks.append(
            f"[{idx}] {s.get('title', sk)}\n"
            f"Analysis of the uploaded file:\n{analysis[:6000]}"
        )
        source_entries.append({
            "id": str(idx),
            "title": s.get("title", sk),
            "s3_key": sk,
        })

    if not blocks:
        return write_research(state, events, t0)

    # Auxiliary web evidence: included when the planner ran a web
    # probe alongside upload_analyzer (e.g., off-domain upload, concise
    # depth). The upload remains the SUBJECT of the answer — every
    # paragraph anchors on what the file says — but web context is used
    # liberally to ELABORATE on the concepts, tools, and entities the
    # file mentions, so the user gets a deeper explanation of what the
    # file is actually about.
    web_context_block = ""
    web_source_entries: list[dict] = []
    if web_results:
        next_idx = len(source_entries) + 1
        web_lines: list[str] = []
        # Allow up to 5 web sources × 1200 chars — generous enough for
        # the writer to draw multi-sentence elaborations from each.
        for r in web_results[:5]:
            url = (r.get("url") or "").strip()
            title = (r.get("title") or url or "Web result").strip()
            snippet = (r.get("snippet") or "").strip()
            page_text = (web_page_texts or {}).get(url, "").strip()
            body = (page_text[:1200] if page_text else snippet[:600]).strip()
            if not body:
                continue
            web_lines.append(
                f"[{next_idx}] {title}\n"
                f"URL: {url}\n"
                f"Excerpt: {body}"
            )
            web_source_entries.append({
                "id": str(next_idx),
                "title": title,
                "url": url,
            })
            next_idx += 1
        if web_lines:
            web_context_block = (
                "\n\nWeb context — USE LIBERALLY to elaborate on the "
                "concepts, tools, and entities the file mentions. The "
                "FILE is still the subject (every section of your "
                "answer must come from something the file actually "
                "discusses), but web context fleshes out the WHY/WHAT/"
                "HOW behind each topic so the reader gets a deep "
                "explanation rather than a bare summary:\n\n"
                + "\n\n---\n\n".join(web_lines)
            )

    _emit_status(
        events,
        f"Summarizing {len(upload_sources)} uploaded document"
        f"{'s' if len(upload_sources) != 1 else ''} concisely...",
    )

    sources_text = "\n\n---\n\n".join(blocks)
    multi = len(source_entries) > 1

    has_web = bool(web_context_block)

    if multi:
        multi_rules = (
            f"\n\nIMPORTANT — {len(source_entries)} files were attached.\n"
            "- COVER EVERY FILE. Do NOT silently drop files.\n"
            "- Use a short labelled paragraph (or one bullet) per file: "
            "start each block with the filename in bold, then the 2-3 "
            "most important concrete facts from that file, cited as "
            "`[N]` matching the bracket above.\n"
            "- If useful, end with a single sentence that compares or "
            "connects the files (only if the analyses actually support "
            "the comparison — no generic filler).\n"
            "- Overall length: 1-3 short sentences per file when no "
            "web context is given; 2-5 sentences per file (with web "
            "elaboration) when web context is provided."
        )
        if has_web and is_detailed:
            length_rule = (
                "- Length: roughly 4-8 sentences per file (so ~12-25 "
                "sentences total for 3 files). User asked for DEPTH — "
                "use web context to thoroughly explain the most "
                "important topics in each file. No `## Bottom line`."
            )
        elif has_web:
            length_rule = (
                "- Length: roughly 2-5 sentences per file (so ~6-15 "
                "sentences total for 3 files). Use web context to "
                "elaborate the most important topic in each file. "
                "No `## Bottom line`."
            )
        else:
            length_rule = (
                "- Length: roughly 1-3 sentences per file (so ~3-9 "
                "sentences total for 3 files). No `## Bottom line`."
            )
    else:
        multi_rules = ""
        if has_web and is_detailed:
            length_rule = (
                "- Length: 4-7 short paragraphs (roughly 18-35 "
                "sentences). User asked for DEPTH — walk through every "
                "major topic the file covers in order, anchoring each "
                "paragraph on a distinct topic from the file and then "
                "using web context to explain in depth: HOW the "
                "approach/tool/method works, WHAT it means in "
                "practice, WHY the file picks it, what tradeoffs "
                "exist. Light section headings (`## Topic name`) are "
                "ENCOURAGED — one heading per major topic the file "
                "covers (e.g. one heading per architecture layer, per "
                "phase, per principle), in the order the file presents "
                "them. Use the file's own terminology for headings. "
                "Do NOT use generic research-paper headings like "
                "'Context and evidence base', 'Limitations and "
                "caveats', or 'Bottom line' — those are wrong here. "
                "Bullet lists are fine where the document itself "
                "enumerates items (layers, phases, principles)."
            )
        elif has_web:
            length_rule = (
                "- Length: 2-4 short paragraphs (roughly 8-16 "
                "sentences). Each paragraph anchors on a distinct "
                "topic the file actually covers, then uses web "
                "context to explain HOW it works / WHAT it means / "
                "WHY it matters. Light section headings (one to "
                "three short `## Heading` lines) are OK if the file "
                "naturally splits into distinct topics — otherwise "
                "use plain paragraphs. No `## Bottom line` block. "
                "Bullet lists are fine where the document itself "
                "enumerates items."
            )
        else:
            length_rule = (
                "- Length: 3-7 sentences total. No section headings. "
                "No `## Bottom line`. No bullet lists unless the "
                "document itself enumerates items (e.g. a checklist, "
                "a list of attendees) — in which case a short bullet "
                "list mirroring the document's own structure is fine."
            )

    # Anchor rules: with vs without auxiliary web context. When web is
    # present we still REQUIRE the file to be the subject — every
    # paragraph must start from something the file says — but web is
    # used liberally to elaborate, not just for one-line definitions.
    if has_web:
        outside_rule = (
            "- The UPLOADED FILE is the subject of the answer. EVERY "
            "paragraph must START from something the file actually "
            "says (a topic, claim, target, design choice, recommended "
            "approach). Then USE web context generously to elaborate: "
            "explain what the mentioned tools/concepts/methods are, "
            "how they work, why the file picked them, what tradeoffs "
            "exist — so the reader gets a deep explanation of the "
            "FILE's content, not a generic summary.\n"
            "- Cite the file with its `[N]` bracket and cite each "
            "web source with its matching `[N]` bracket. If a "
            "sentence uses BOTH, cite both: `[1][3]`.\n"
            "- Never let web facts contradict or replace what the "
            "file says. If the web disagrees with the file, defer "
            "to the file (it is the subject, not the web).\n"
            "- Do NOT introduce topics the file does not mention. "
            "Web is for elaborating ON the file's topics, not "
            "wandering off to adjacent ones."
        )
        length_modifier = ""
    else:
        outside_rule = (
            "- Every factual claim MUST trace to the upload. Do NOT "
            'add context from outside the file (no "USCIS generally '
            'manages applicant flow" unless the document itself '
            "says so)."
        )
        length_modifier = ""

    prompt = f"""The user uploaded {'documents' if multi else 'a document'} and asked: {query}

Resolved query: {resolved_query or query}

Uploaded document(s) — THIS IS THE PRIMARY SUBJECT:
{sources_text}{web_context_block}

Write the user {('a deep explanation' if has_web else 'a short, natural explanation')} of what {'these documents are' if multi else 'this document is'} {('about, anchored on the file and elaborated with web context' if has_web else '')},
grounded in the uploaded analysis above. Cite each upload inline as
`[N]` matching the bracket shown next to each file above. If you use
any web context, cite it with its matching `[N]` bracket too.

Rules:
{length_rule}{length_modifier}
- Lead with a one-sentence description of what the document IS
  (a biometric appointment notice, a course syllabus, a medical report,
  a resume, a product proposal, etc.).
- Then walk through the {('major topics the file covers, elaborating each with web context' if has_web else '2-4 most important concrete facts FROM THE FILE')}:
  {('design choices, named tools/methods, performance targets, phases, recommendations — whatever the document organizes itself around. For each, use web context to explain what it is and why it matters.' if has_web else 'dates, times, locations, names, amounts, required actions, deadlines, numeric targets, recommended approach — whatever the document itself highlights. Stay specific; do NOT pad with generic domain commentary.')}
- If the document specifies an action the user should take, state it
  plainly in one sentence at the end.
{outside_rule}
- NEVER reply with "please provide more information" or "upload the
  document" — you already have the analysis above.{multi_rules}"""

    if web_context_block and is_detailed:
        system_prompt = (
            "You explain user-uploaded documents in DEPTH, using web "
            "context to thoroughly elaborate on the concepts, tools, "
            "and methods the file mentions. The FILE is always the "
            "subject — every section anchors on a topic the file "
            "actually covers, in the file's own order — and web is the "
            "elaboration layer that explains how/what/why. Use the "
            "file's own terminology for any section headings. Stay "
            "specific. Cite both file and web."
        )
        max_tokens = 2800
    elif web_context_block:
        system_prompt = (
            "You explain user-uploaded documents using auxiliary web "
            "context to elaborate on the concepts the file mentions. "
            "The FILE is always the subject; web is the elaboration "
            "layer. Stay specific, cite both file and web."
        )
        max_tokens = 1600
    else:
        system_prompt = (
            "You summarize user-uploaded documents in plain language. "
            "Stay grounded in the analysis you are given. Be concrete "
            "and brief."
        )
        max_tokens = 800

    try:
        answer = call_nova_pro(
            prompt,
            system_prompt=system_prompt,
            max_tokens=max_tokens,
            temperature=0.2,
        ).strip()
    except Exception as e:
        sys.stderr.write(f"[writer.upload_concise] LLM failed: {e}\n")
        sys.stderr.flush()
        answer = ""

    if not answer:
        answer = (
            "I was able to read your uploaded document but couldn't "
            "assemble a summary of it. Please try asking a more specific "
            "question about the file."
        )

    answer = _strip_lead_label(answer)
    answer, _ = _trim_citation_bombs(answer, max_per_clump=2)

    elapsed = int((time.time() - t0) * 1000)
    sys.stderr.write(
        f'[writer.upload_concise] query="{query[:60]}" '
        f'uploads={len(upload_sources)} '
        f'web_aux={len(web_source_entries)} '
        f'answer_chars={len(answer)} '
        f'elapsed_ms={elapsed}\n'
    )
    sys.stderr.flush()

    return {
        "answer": answer,
        "sources": source_entries + web_source_entries,
        "mapped_sources": [],
        "sub_questions": [resolved_query or query],
        "fact_registry": [],
        "critic_issues": [],
        "pending_events": events,
    }


def write_concise(
    state: DecipherAgentState,
    events: list[dict],
    t0: float,
) -> dict:
    """Concise path — reuses the existing 2-4 sentence synthesizer. The
    `answer_style` from the Planner currently only influences research,
    but we preserve the hook here so Phase 3c can extend concise styles
    (brief / one-liner / factoid-with-context) without changing callers.
    """
    query = state.get("query", "") or ""
    intent_plan = state.get("intent_plan", {}) or {}
    resolved_query = (
        state.get("resolved_query", "")
        or intent_plan.get("resolved_query", "")
        or query
    )
    retrieved_chunks = state.get("retrieved_chunks", []) or []
    web_results = state.get("web_results", []) or []
    web_page_texts = state.get("web_page_texts", {}) or {}
    critic_issues = state.get("critic_issues", []) or []
    critic_feedback = _format_critic_feedback(critic_issues) if critic_issues else ""

    result = _concise_synthesis(
        query, retrieved_chunks, web_results, web_page_texts, events, t0,
        resolved_query=resolved_query,
        critic_feedback=critic_feedback,
    )
    result["critic_issues"] = []
    result["fact_registry"] = []
    return result


def writer_node(state: DecipherAgentState) -> dict:
    """LangGraph node. Dispatches to research / concise / conversational
    paths based on query_type. Produces the same state shape as
    synthesize_node plus `fact_registry`.
    """
    events: list[dict] = []
    t0 = time.time()

    query_type = state.get("query_type", "") or ""
    retrieved_chunks = state.get("retrieved_chunks", []) or []
    web_results = state.get("web_results", []) or []
    deep_read_texts = state.get("deep_read_texts", {}) or {}
    web_page_texts = state.get("web_page_texts", {}) or {}

    if (
        not retrieved_chunks
        and not web_results
        and not deep_read_texts
        and not web_page_texts
        and query_type not in ("conversational",)
    ):
        fallback = (
            "I wasn't able to gather enough information to answer this question. "
            "Please try rephrasing or providing more detail."
        )
        return {
            "answer": fallback,
            "sources": [],
            "pending_events": events,
            "critic_issues": [],
            "fact_registry": [],
        }

    if query_type in ("simple_fact", "realtime"):
        return write_concise(state, events, t0)

    # Upload-primary routing — gated on whether KB chunks are present,
    # NOT on depth:
    #  - KB chunks present (in-domain upload)  → full research writer,
    #    which can cite KB+web alongside the upload and produce a
    #    structured in-depth answer.
    #  - No KB chunks, upload only             → write_concise_upload
    #    (short natural summary, upload-anchored).
    #  - No KB chunks + web context (off-domain upload that triggered
    #    the web probe, any depth) → write_concise_upload, which scales
    #    its length/elaboration off `upload_depth` directly. This keeps
    #    off-domain "explain in detail" out of the rigid research-writer
    #    scaffolding (no "Context and evidence base" / "Limitations and
    #    caveats" / "Bottom line" headings on a personal product
    #    proposal) while still producing a deeper answer.
    intent_plan = state.get("intent_plan", {}) or {}
    state_sources = state.get("sources", []) or []
    has_upload_source = any(s.get("is_upload") for s in state_sources)
    if intent_plan.get("upload_primary") and has_upload_source and not retrieved_chunks:
        return write_concise_upload(state, events, t0)

    return write_research(state, events, t0)
