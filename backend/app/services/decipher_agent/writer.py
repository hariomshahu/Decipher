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
from app.services.llm import call_nova_pro


DRAFT_MAX_TOKENS = 5000
DRAFT_FALLBACK_MAX_TOKENS = 4000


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
    allowed_headings_literal += "\n  - `## Bottom line`"

    registry_block = _format_fact_registry_block(fact_registry)
    mapped_block = _format_mapped_blocks_for_draft(mapped)

    prior_answer_note = _format_prior_answer_note(conversation_memory)
    style_note = _format_intent_style_note(intent_plan)

    num_sources = len(mapped)
    opening_id = mapped[0]["source_id"] if mapped else 1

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

1. **Lead paragraph (3 sentences max).** Begin the answer DIRECTLY with a 2-3 sentence prose paragraph that frames the issue and contains ONE concrete statistic with exactly ONE inline citation (e.g., `[{opening_id}]`). Do NOT prefix this paragraph with any label such as `Opening:`, `Lead:`, `Introduction:`, `Summary:`, or a bold header — start the very first character of the answer with the first word of the sentence itself. This lead paragraph is the ONLY prose paragraph allowed.
2. **Section headings (HARD WHITELIST).** The ONLY allowed `##` headings in your answer are:
{allowed_headings_literal}
   Each section heading line MUST start with `## ` followed by the EXACT heading text from this list — no paraphrasing, no synonyms, no additions. Emitting ANY heading not in this list — including but not limited to `Additional cross-cutting evidence`, `Other findings`, `Cross-cutting evidence`, `Further notes`, `Supporting evidence`, `Summary`, `Conclusion`, `Overview`, or `Analysis` — is a critical failure. If you have leftover material that doesn't fit any section, put it in `Bottom line` or drop it.
3. **Bullets only inside sections.** Every line inside a section after the heading MUST start with `- `. No sub-bullets, no sub-headings.
4. **One fact per bullet.** Each bullet corresponds to one canonical fact (F1, F2, ...) from the registry. Cite `[A]` for single-source facts, `[A][B]` for two-source facts, and `[A][B][C]` ONLY when a fact has 3+ supporting_ids in the registry AND they all actually support the SAME claim. Never stack 4+ citations in a row.
5. **Anti-projection rule.** You may ONLY attach a specific number/magnitude to the sources listed in that fact's `supporting_ids`. Do NOT copy a magnitude from F3 onto a bullet that cites only F5 — that is a factual hallucination.
6. **Deep, data-rich bullets (HARD requirement).** Each bullet MUST be 50-90 words and pack FOUR things:
   - (a) **What**: the specific intervention / finding / claim from the canonical fact,
   - (b) **Mechanism**: the causal chain, paraphrased from the cited source's `Mechanism` field,
   - (c) **Magnitude / setting**: the concrete number/range/population from `Effect size` and/or `Setting` (use the registry's `magnitude` field as the anchor),
   - (d) **Caveat** when the source calls one out.

   A bullet like "*Supplementary feeding reduces malnutrition [X]*" is a **critical failure** — name the source without explaining it.
7. **Coverage.** Every high/medium-confidence fact in the registry must appear at least once. Low-confidence facts can be used as supporting detail but are optional.
8. **Dedupe.** Do NOT emit two bullets that state the same claim with different citations — collapse them into one bullet citing both.
9. **Bottom line.** End with `## Bottom line` followed by 3-4 bullets summarizing the strongest synthesized conclusions. Each bullet cites at most 2 sources.
10. **No sources/references appendix** — the UI renders source badges separately.
11. **Honesty.** Never invent facts or numbers. If the registry does not contain a magnitude for a claim, state the claim without a magnitude rather than inventing one.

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

    _emit_status(
        events,
        f"Summarizing {len(upload_sources)} uploaded document"
        f"{'s' if len(upload_sources) != 1 else ''} concisely...",
    )

    sources_text = "\n\n---\n\n".join(blocks)
    multi = len(source_entries) > 1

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
            "- Overall length: 1-3 short sentences per file, not a long "
            "research report."
        )
        length_rule = (
            "- Length: roughly 1-3 sentences per file (so ~3-9 sentences "
            "total for 3 files). No `## Bottom line`."
        )
    else:
        multi_rules = ""
        length_rule = (
            "- Length: 3-7 sentences total. No section headings. "
            "No `## Bottom line`. No bullet lists unless the document "
            "itself enumerates items (e.g. a checklist, a list of "
            "attendees) — in which case a short bullet list mirroring "
            "the document's own structure is fine."
        )

    prompt = f"""The user uploaded {'documents' if multi else 'a document'} and asked: {query}

Resolved query: {resolved_query or query}

Uploaded document(s):
{sources_text}

Write the user a short, natural explanation of what {'these documents are' if multi else 'this document is'},
using ONLY facts present in the analysis above. Cite each upload inline
as `[N]` matching the bracket shown next to each file above.

Rules:
{length_rule}
- Lead with a one-sentence description of what the document IS
  (a biometric appointment notice, a course syllabus, a medical report,
  a resume, etc.).
- Then surface the 2-4 most important concrete facts: dates, times,
  locations, names, amounts, required actions, deadlines — whatever the
  document actually highlights. Stay specific; do NOT pad with generic
  domain commentary ("the process is essential for verifying identity…").
- If the document specifies an action the user should take, state it
  plainly in one sentence at the end.
- Every factual claim MUST trace to the upload. Do NOT add context from
  outside the file (no "USCIS generally manages applicant flow" unless
  the document itself says so).
- NEVER reply with "please provide more information" or "upload the
  document" — you already have the analysis above.{multi_rules}"""

    try:
        answer = call_nova_pro(
            prompt,
            system_prompt=(
                "You summarize user-uploaded documents in plain language. "
                "Stay grounded in the analysis you are given. Be concrete "
                "and brief."
            ),
            max_tokens=800,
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
        f'uploads={len(upload_sources)} answer_chars={len(answer)} '
        f'elapsed_ms={elapsed}\n'
    )
    sys.stderr.flush()

    return {
        "answer": answer,
        "sources": source_entries,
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

    # Upload-primary routing:
    #  - "concise" depth + only upload evidence → short natural summary
    #    (1-3 sentences per file, no rigid scaffolding).
    #  - "detailed" depth OR any external evidence present → full
    #    research writer, which can cite KB/web alongside the upload
    #    and produce an in-depth structured answer.
    intent_plan = state.get("intent_plan", {}) or {}
    state_sources = state.get("sources", []) or []
    has_upload_source = any(s.get("is_upload") for s in state_sources)
    only_upload_evidence = (
        has_upload_source
        and not retrieved_chunks
        and not web_results
        and not web_page_texts
    )
    upload_depth = (intent_plan.get("upload_depth") or "concise").lower()
    if (
        intent_plan.get("upload_primary")
        and only_upload_evidence
        and upload_depth != "detailed"
    ):
        return write_concise_upload(state, events, t0)

    return write_research(state, events, t0)
