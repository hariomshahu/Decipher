"""
Fact registry — clusters mapped findings into canonical, multi-source facts.

Phase 3a component of the role-based redesign. Runs between the map and
reduce stages. Takes the per-source structured findings produced by the
mapper and collapses them into a smaller set of canonical facts, each
carrying:

    - `claim`:           a single-sentence canonical statement of the
                         finding (entity + mechanism + outcome).
    - `entity`:          the program / intervention / organization the
                         fact is about (e.g. "Chile National Nutrition
                         Program", "WFP school feeding", "NVIDIA").
    - `magnitude`:       the quantified effect size if the cluster agrees
                         on one ("28% reduction", "$6.6B revenue"), else "".
    - `category`:        a short tag ("effectiveness", "scale",
                         "mechanism", "caveat", "cost"). The draft stage
                         uses this to allocate facts across sections.
    - `supporting_ids`:  the `source_id`s from mapped_sources whose
                         findings contributed to this fact. This is how
                         the writer gets multi-source citations ([1][4][7])
                         onto a single bullet.
    - `confidence`:      "high" | "medium" | "low" — "high" means 3+
                         sources agree, "medium" means 2, "low" means 1.

Rationale — why a registry instead of feeding mapped_sources directly to
reduce:
  - The old reducer produced the "copy-paste hallucination" failure mode
    where one headline statistic was projected onto multiple sources'
    bullets even when those sources never reported it. The registry
    forces a join BEFORE drafting, so only claims that actually co-occur
    get multi-cited.
  - The old reducer also produced "one bullet per source" filler when
    sources repeated each other. The registry collapses duplicates so
    the draft stage sees 10-15 high-signal facts instead of 25 shallow
    bullets.
"""

from __future__ import annotations

import json
import re
import sys
import time

from app.services.llm import call_nova_pro, parse_json_response


_REGISTRY_PROMPT = """You are consolidating per-source research findings into a compact registry of CANONICAL FACTS for a downstream writer.

Each mapped source below has structured fields (findings, mechanism, effect_size, population_setting, caveats). Your job is to CLUSTER findings that describe the same claim about the same entity, and emit one canonical fact per cluster with the list of supporting source IDs.

Input mapped sources:
---
{mapped_sources}
---

The user's resolved query was: "{resolved_query}"
Sub-questions the research aimed to cover:
{sub_questions}

Return strict JSON:
{{
  "facts": [
    {{
      "claim":          "<=30 word canonical sentence stating WHAT the fact is",
      "entity":         "<the program / intervention / org / company the fact is about; short phrase>",
      "magnitude":      "<the quantified effect IF the cluster agrees on one, else empty string>",
      "category":       "effectiveness" | "scale" | "mechanism" | "caveat" | "cost" | "context" | "other",
      "supporting_ids": [<source_id ints>],
      "confidence":     "high" | "medium" | "low"
    }},
    ...
  ]
}}

Clustering rules:
1. Two findings cluster together only if they describe the same ENTITY and the same CLAIM axis (e.g. "X reduces stunting" and "X reduces stunting by 28%" cluster; "X reduces stunting" and "X improves enrollment" do NOT).
2. If a magnitude is in the cluster, only set `magnitude` if ALL sources in `supporting_ids` actually quote it. If sources quote different numbers, use a range like "12-28%" and keep confidence at most "medium".
3. A cluster of 3+ sources that agree => confidence "high".
4. A cluster of 2 sources => "medium". A single source => "low".
5. Prefer 8-20 facts overall. Drop findings that are meta-language about the document ("the study aims to…", "baseline survey") and findings with no entity.
6. Do NOT invent source_ids. Every id in supporting_ids must appear in the Input mapped sources above.
7. Do NOT invent magnitudes. If no source quotes a number, leave magnitude as "".
8. Keep claim text grounded — do NOT editorialize or add interpretation that the mapped findings don't support.

Return valid JSON only.
"""


def _format_mapped_for_registry(mapped: list[dict], limit: int = 30) -> str:
    """Compact render of mapped sources — just enough for the registry LLM
    to cluster. We intentionally include mechanism / effect_size /
    population_setting / caveats here because the registry builds ON those.
    """
    blocks: list[str] = []
    for m in mapped[:limit]:
        sid = m.get("source_id")
        title = (m.get("title") or "")[:120]
        entity_hint = (m.get("entity") or m.get("program") or "")[:80]
        findings = m.get("key_findings") or []
        findings_text = "\n".join(f"    - {str(f)[:220]}" for f in findings if f)
        mechanism = (m.get("mechanism") or "").strip()[:300]
        effect_size = (m.get("effect_size") or "").strip()[:200]
        population = (m.get("population_setting") or "").strip()[:200]
        caveats = (m.get("caveats") or "").strip()[:250]
        lines = [f"[{sid}] {title}"]
        if entity_hint:
            lines.append(f"  entity_hint: {entity_hint}")
        lines.append(f"  findings:\n{findings_text or '    (none)'}")
        if mechanism:
            lines.append(f"  mechanism: {mechanism}")
        if effect_size:
            lines.append(f"  effect_size: {effect_size}")
        if population:
            lines.append(f"  population_setting: {population}")
        if caveats:
            lines.append(f"  caveats: {caveats}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) if blocks else "(no mapped sources)"


_ALLOWED_CATEGORIES = {
    "effectiveness", "scale", "mechanism", "caveat",
    "cost", "context", "other",
}
_ALLOWED_CONFIDENCE = {"high", "medium", "low"}


def _normalize_fact(raw: dict, valid_source_ids: set[int]) -> dict | None:
    """Clean one fact dict from the LLM output. Drop entries with no
    supporting_ids that intersect valid_source_ids or no claim."""
    if not isinstance(raw, dict):
        return None
    claim = str(raw.get("claim", "")).strip()[:400]
    if not claim or len(claim.split()) < 3:
        return None
    entity = str(raw.get("entity", "")).strip()[:120]
    magnitude = str(raw.get("magnitude", "")).strip()[:120]
    category = str(raw.get("category", "other")).strip().lower()
    if category not in _ALLOWED_CATEGORIES:
        category = "other"
    confidence = str(raw.get("confidence", "low")).strip().lower()
    if confidence not in _ALLOWED_CONFIDENCE:
        confidence = "low"
    raw_ids = raw.get("supporting_ids") or []
    if not isinstance(raw_ids, list):
        return None
    ids: list[int] = []
    for v in raw_ids:
        try:
            iv = int(v)
        except (TypeError, ValueError):
            continue
        if iv in valid_source_ids and iv not in ids:
            ids.append(iv)
    if not ids:
        return None
    if len(ids) >= 3:
        confidence = "high"
    elif len(ids) == 2 and confidence == "low":
        confidence = "medium"
    return {
        "claim": claim,
        "entity": entity,
        "magnitude": magnitude,
        "category": category,
        "supporting_ids": ids,
        "confidence": confidence,
    }


def _heuristic_registry(mapped: list[dict]) -> list[dict]:
    """Conservative fallback when the LLM call fails: one fact per source,
    drawn from its top non-hedged finding. No cross-source clustering.
    Confidence=low. Keeps the pipeline running without inventing joins.
    """
    facts: list[dict] = []
    for m in mapped[:30]:
        sid = m.get("source_id")
        if sid is None:
            continue
        findings = [
            f for f in (m.get("key_findings") or [])
            if isinstance(f, str) and f.strip()
        ]
        claim = findings[0] if findings else (m.get("evidence") or "").strip()
        if not claim:
            continue
        entity = (m.get("entity") or m.get("title") or "").strip()[:120]
        magnitude = (m.get("effect_size") or "").strip()[:120]
        facts.append({
            "claim": claim[:400],
            "entity": entity,
            "magnitude": magnitude,
            "category": "other",
            "supporting_ids": [int(sid)],
            "confidence": "low",
        })
    return facts[:20]


def build_fact_registry(
    mapped_sources: list[dict],
    resolved_query: str,
    sub_questions: list[str] | None = None,
) -> list[dict]:
    """Cluster mapped findings into canonical facts with multi-source support.

    Always returns a list of fact dicts (possibly empty). Falls back to a
    heuristic 1-fact-per-source registry if the LLM call fails or returns
    garbage — we never block the writer.
    """
    if not mapped_sources:
        return []

    t0 = time.time()
    valid_ids = {
        int(m.get("source_id"))
        for m in mapped_sources
        if isinstance(m, dict) and m.get("source_id") is not None
    }
    sub_q_text = "\n".join(f"  - {q}" for q in (sub_questions or [])) or "  (none)"

    prompt = _REGISTRY_PROMPT.format(
        mapped_sources=_format_mapped_for_registry(mapped_sources),
        resolved_query=(resolved_query or "")[:400],
        sub_questions=sub_q_text,
    )

    try:
        raw = call_nova_pro(
            prompt,
            system_prompt=(
                "You are a careful evidence synthesizer. You cluster findings "
                "ONLY when the underlying sources actually agree. Return valid "
                "JSON only."
            ),
            max_tokens=2200,
            temperature=0.1,
        )
        parsed = parse_json_response(raw)
    except Exception as e:
        sys.stderr.write(f"[fact_registry] LLM call failed: {e}\n")
        sys.stderr.flush()
        return _heuristic_registry(mapped_sources)

    if not isinstance(parsed, dict):
        sys.stderr.write("[fact_registry] non-dict response, using heuristic\n")
        return _heuristic_registry(mapped_sources)

    raw_facts = parsed.get("facts") or []
    if not isinstance(raw_facts, list):
        return _heuristic_registry(mapped_sources)

    cleaned: list[dict] = []
    for r in raw_facts:
        f = _normalize_fact(r, valid_ids)
        if f:
            cleaned.append(f)

    if not cleaned:
        sys.stderr.write("[fact_registry] 0 valid facts from LLM, using heuristic\n")
        cleaned = _heuristic_registry(mapped_sources)

    cleaned.sort(
        key=lambda f: (
            {"high": 0, "medium": 1, "low": 2}[f["confidence"]],
            -len(f["supporting_ids"]),
        )
    )

    # Low-signal fact filter. Facts with no magnitude AND a generic
    # category AND non-high confidence produce the shallow bullets the
    # verifier keeps flagging. Drop them, but keep a floor of 6 facts
    # so small-evidence queries still have something to draft from.
    _MIN_FACT_FLOOR = 6
    low_signal = {
        i for i, f in enumerate(cleaned)
        if f.get("confidence") != "high"
        and not (f.get("magnitude") or "").strip()
        and (f.get("category") or "other") in ("other", "context")
    }
    if low_signal and (len(cleaned) - len(low_signal)) >= _MIN_FACT_FLOOR:
        dropped = len(low_signal)
        cleaned = [f for i, f in enumerate(cleaned) if i not in low_signal]
        sys.stderr.write(
            f"[fact_registry] filtered {dropped} low-signal fact(s) "
            f"(no magnitude + generic category + non-high confidence)\n"
        )
        sys.stderr.flush()

    elapsed = int((time.time() - t0) * 1000)
    by_conf: dict[str, int] = {"high": 0, "medium": 1, "low": 2}
    by_conf = {"high": 0, "medium": 0, "low": 0}
    for f in cleaned:
        by_conf[f["confidence"]] += 1
    sys.stderr.write(
        f"[fact_registry] mapped={len(mapped_sources)} facts={len(cleaned)} "
        f"(high={by_conf['high']} medium={by_conf['medium']} low={by_conf['low']}) "
        f"elapsed_ms={elapsed}\n"
    )
    sys.stderr.flush()

    return cleaned


def format_registry_for_draft(
    facts: list[dict],
    retrieval_plan: list[dict] | None = None,
) -> str:
    """Render the fact registry for the draft/reduce prompt. Optionally
    groups facts by sub-question using the retrieval_plan — the writer
    uses that grouping to allocate facts across sections.
    """
    if not facts:
        return "(no facts)"

    sections: list[str] = []
    if retrieval_plan:
        for i, item in enumerate(retrieval_plan, start=1):
            sq = (item.get("sub_question") or "").strip()
            if not sq:
                continue
            sections.append(f"### Sub-question {i}: {sq}")
            for f in facts:
                sections.append(_fact_line(f))
        sections.append("")

    sections.append("### All canonical facts")
    for f in facts:
        sections.append(_fact_line(f))
    return "\n".join(sections)


def _fact_line(f: dict) -> str:
    ids = f.get("supporting_ids") or []
    citations = "".join(f"[{i}]" for i in ids)
    parts = [f"- {f.get('claim','')} {citations}"]
    tail_bits: list[str] = []
    entity = f.get("entity", "").strip()
    magnitude = f.get("magnitude", "").strip()
    category = f.get("category", "")
    confidence = f.get("confidence", "")
    if entity:
        tail_bits.append(f"entity: {entity}")
    if magnitude:
        tail_bits.append(f"magnitude: {magnitude}")
    if category and category != "other":
        tail_bits.append(f"category: {category}")
    if confidence:
        tail_bits.append(f"confidence: {confidence}")
    if tail_bits:
        parts.append("  (" + "; ".join(tail_bits) + ")")
    return "\n".join(parts)
