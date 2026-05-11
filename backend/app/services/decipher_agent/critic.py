"""
Answer critic for the Decipher Agent.

Runs after synthesis (and after direct concise answers) to evaluate whether the
produced answer is good enough to ship, or whether a targeted refinement pass
is warranted. Always fails open — any exception returns a "pass" verdict so the
user is never blocked.

Three critic profiles, selected by `query_type`:

- research       : coverage critic + fact-check critic in parallel.
- simple_fact    : concise critic (deflection / missing-number / citation-align).
- realtime       : concise critic (same as simple_fact).
- conversational : critic is skipped entirely at the graph level.

All critics share one verdict schema so the graph's router can treat them
uniformly:

    {
      "verdict": "pass" | "needs_refinement",
      "issues": [
        {
          "type": "gap" | "unsupported_claim" | "deflection"
                  | "missing_number" | "wrong_classification",
          "description": str,
          "suggested_action": "search_web:<q>" | "search_kb:<q>" |
                              "rewrite" | "reclassify:<new_type>"
        },
        ...
      ],
      "coverage_score": int,   # 0-10
      "accuracy_score": int,   # 0-10
    }
"""

from __future__ import annotations

import concurrent.futures
import re
import sys
import time

from app.services.llm import (
    call_nova_pro,
    call_nova_pro_structured,
    parse_json_response,
    structured_outputs_enabled,
)
from app.services.decipher_agent.prompts import (
    COVERAGE_CRITIC_PROMPT,
    FACTCHECK_CRITIC_PROMPT,
    CONCISE_CRITIC_PROMPT,
    DEPTH_CRITIC_PROMPT,
)


# JSON-schema fragments for the critic outputs. We share one base shape
# with two issue-list variants (research-style with locator fields,
# concise-style without) so the schemas stay aligned with `_normalize_issues`
# and the surgical rewriter contract. Every field is permissive — Nova
# emits these via toolUse, and the per-call cleanup in `_normalize_issues`
# is still the source of truth for shape validation.
_RESEARCH_ISSUE_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string"},
        "description": {"type": "string"},
        "suggested_action": {"type": "string"},
        "bullet_index": {"type": "integer"},
        "section": {"type": "string"},
        "full_text": {"type": "string"},
        "citations": {
            "type": "array",
            "items": {"type": "integer"},
        },
    },
    "required": ["type", "description", "suggested_action"],
}


_COVERAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "needs_refinement"]},
        "issues": {"type": "array", "items": _RESEARCH_ISSUE_SCHEMA},
        "coverage_score": {"type": "integer", "minimum": 0, "maximum": 10},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "issues"],
}


_ACCURACY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "needs_refinement"]},
        "issues": {"type": "array", "items": _RESEARCH_ISSUE_SCHEMA},
        "accuracy_score": {"type": "integer", "minimum": 0, "maximum": 10},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "issues"],
}


def _call_critic(
    prompt: str,
    system_prompt: str,
    schema: dict,
    max_tokens: int,
    temperature: float = 0.1,
) -> dict:
    """Centralized critic invocation that picks the structured path
    when ``DECIPHER_STRUCTURED_OUTPUTS`` is enabled and the legacy
    text+parse path otherwise. Both paths return a dict so callers
    don't branch."""
    if structured_outputs_enabled():
        try:
            return call_nova_pro_structured(
                prompt,
                json_schema=schema,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        except Exception as e:
            sys.stderr.write(
                f"[critic] structured path failed; falling back: {e}\n"
            )
            sys.stderr.flush()
    raw = call_nova_pro(
        prompt,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    parsed = parse_json_response(raw)
    return parsed if isinstance(parsed, dict) else {}

_ISSUE_TYPES = {
    "gap",
    "unsupported_claim",
    "deflection",
    "missing_number",
    "wrong_classification",
    "shallow_bullet",
}

_CITATION_RE = re.compile(r"\[(\d+)\]")

_BULLET_LINE_RE = re.compile(r"^\s*[-*]\s+(.+)$")
_SECTION_HEADING_RE = re.compile(r"^\s*#{1,6}\s*(.+?)\s*$")
_NUMBER_TOKEN_RE = re.compile(
    r"""
    \b
    (
        \d+(?:\.\d+)?\s*%              # 28% / 12.5%
        | \$\s*\d[\d,]*(?:\.\d+)?      # $6.61
        | \d+(?:\.\d+)?\s*(?:rr|ci)    # RR:1.04
        | \d{2,}(?:\s*-\s*\d{2,})?     # 28-40, 55
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

_BOTTOM_LINE_HEADING_RE = re.compile(
    r"^\s*#{1,6}\s*(bottom\s*line|summary|takeaway|key\s*takeaways?)\s*$",
    re.IGNORECASE,
)


def _safe_int(val, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _passed_verdict(reason: str = "") -> dict:
    return {
        "verdict": "pass",
        "issues": [],
        "coverage_score": 10,
        "accuracy_score": 10,
        "reason": reason,
    }


def _normalize_issues(raw_issues) -> list[dict]:
    """Clean and validate critic-emitted issues. Drops malformed entries.

    Preserves optional locator fields (bullet_index, section, full_text,
    citations) when present — these are used by the surgical rewriter to
    target a single bullet instead of regenerating the whole answer.
    """
    if not isinstance(raw_issues, list):
        return []
    cleaned: list[dict] = []
    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        itype = str(item.get("type", "")).strip().lower()
        if itype not in _ISSUE_TYPES:
            continue
        desc = str(item.get("description", "")).strip()[:400]
        action = str(item.get("suggested_action", "")).strip()[:300]
        if not desc or not action:
            continue
        out: dict = {
            "type": itype,
            "description": desc,
            "suggested_action": action,
        }
        bidx = item.get("bullet_index")
        if isinstance(bidx, int) and bidx > 0:
            out["bullet_index"] = bidx
        section = item.get("section")
        if isinstance(section, str) and section.strip():
            out["section"] = section.strip()[:120]
        full_text = item.get("full_text")
        if isinstance(full_text, str) and full_text.strip():
            out["full_text"] = full_text.strip()[:1200]
        cits = item.get("citations")
        if isinstance(cits, list):
            clean_cits = [int(c) for c in cits if isinstance(c, int) or (isinstance(c, str) and c.isdigit())]
            if clean_cits:
                out["citations"] = clean_cits
        cleaned.append(out)
    return cleaned


def _iter_body_bullets(answer: str):
    """Yield (bullet_index, section_heading, text, citations) for every bullet
    OUTSIDE the Bottom line section and OUTSIDE the lead paragraph. Used by
    deterministic checks (shallow-bullet count, duplicate-number detection)
    that we don't want to leave entirely to the LLM critic.
    """
    current_heading: str = ""
    in_bottom_line: bool = False
    bullet_idx = 0
    for line in answer.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        heading_match = _SECTION_HEADING_RE.match(line)
        if heading_match:
            current_heading = heading_match.group(1).strip()
            in_bottom_line = bool(_BOTTOM_LINE_HEADING_RE.match(line))
            continue
        if in_bottom_line:
            continue
        bullet_match = _BULLET_LINE_RE.match(line)
        if not bullet_match:
            continue
        text = bullet_match.group(1).strip()
        citations = [int(m) for m in _CITATION_RE.findall(text)]
        bullet_idx += 1
        yield bullet_idx, current_heading, text, citations


def _count_shallow_bullets(
    answer: str,
    mapped_sources: list[dict],
    word_threshold: int = 45,
) -> tuple[int, int, list[dict]]:
    """Returns (total_body_bullets, shallow_bullets, worst_offenders).

    A bullet is "shallow" if BOTH:
      - it has fewer than `word_threshold` words, AND
      - at least one of its cited sources has non-empty Mechanism / Effect
        size / Population-setting in the mapped sources (i.e. the source
        has depth material the bullet chose not to use).

    `worst_offenders` is a list of dicts (ordered by ascending word count)
    with fields bullet_index, section, word_count, full_text, citations —
    used by the surgical rewriter to target one bullet at a time.
    """
    source_depth = {}
    for m in mapped_sources:
        sid = m.get("source_id")
        if sid is None:
            continue
        has_depth = bool(
            (m.get("mechanism") or "").strip()
            or (m.get("effect_size") or "").strip()
            or (m.get("population_setting") or "").strip()
        )
        source_depth[int(sid)] = has_depth

    total = 0
    shallow: list[dict] = []
    for bullet_idx, heading, text, citations in _iter_body_bullets(answer):
        total += 1
        word_count = len(text.split())
        if word_count >= word_threshold:
            continue
        has_depth_source = any(source_depth.get(c, False) for c in citations)
        if not has_depth_source:
            continue
        shallow.append({
            "bullet_index": bullet_idx,
            "section": heading,
            "word_count": word_count,
            "full_text": text,
            "citations": list(citations),
        })

    shallow.sort(key=lambda x: x["word_count"])
    return total, len(shallow), shallow


def _detect_cross_source_duplicate_numbers(
    answer: str,
    mapped_sources: list[dict],
    min_sources: int = 3,
) -> list[dict]:
    """Detect the specific hallucination pattern where the SAME specific
    numeric finding is attributed to 3+ DIFFERENT sources.

    Pattern: the reducer "latches" onto a headline number (e.g. "28% lower
    risk of underweight", "12% reduced risk of stunting") and copy-pastes it
    into each bullet attributed to different sources — even sources whose
    key_findings do not actually contain that number.

    Returns a list of issue dicts (type=unsupported_claim) for each
    suspicious duplicate.
    """
    source_text = {}
    for m in mapped_sources:
        sid = m.get("source_id")
        if sid is None:
            continue
        blob_parts = []
        for k in ("mechanism", "effect_size", "population_setting", "evidence", "quote"):
            v = m.get(k)
            if isinstance(v, str) and v.strip():
                blob_parts.append(v)
        kf = m.get("key_findings") or []
        for f in kf:
            if isinstance(f, str) and f.strip():
                blob_parts.append(f)
        source_text[int(sid)] = " ".join(blob_parts).lower()

    from collections import defaultdict
    number_to_sources: dict[str, set[int]] = defaultdict(set)
    number_to_bullets: dict[str, list[dict]] = defaultdict(list)

    for bullet_idx, heading, text, citations in _iter_body_bullets(answer):
        if not citations:
            continue
        nums = {m.group(1).strip().lower().replace(" ", "") for m in _NUMBER_TOKEN_RE.finditer(text)}
        for raw_num in nums:
            if len(raw_num) < 2:
                continue
            for cid in citations:
                number_to_sources[raw_num].add(cid)
            number_to_bullets[raw_num].append({
                "bullet_index": bullet_idx,
                "section": heading,
                "full_text": text,
                "citations": list(citations),
            })

    issues: list[dict] = []
    for num, src_ids in number_to_sources.items():
        if len(src_ids) < min_sources:
            continue
        missing_sources: list[int] = []
        for sid in sorted(src_ids):
            blob = source_text.get(sid, "")
            num_normalized = num.replace(",", "")
            if num_normalized not in blob.replace(",", "").replace(" ", "") and num not in blob:
                missing_sources.append(sid)

        if len(missing_sources) >= min_sources - 1:
            offending = number_to_bullets.get(num, [])
            offender_bullets = [
                b for b in offending
                if any(c in missing_sources for c in b.get("citations", []))
            ] or offending
            for b in offender_bullets[:5]:
                issues.append({
                    "type": "unsupported_claim",
                    "description": (
                        f"The figure '{num}' is projected onto source(s) "
                        f"{[c for c in b.get('citations', []) if c in missing_sources] or missing_sources} "
                        f"whose mapped findings do not contain it. This is a "
                        f"copy-paste hallucination: the number was latched "
                        f"onto one source and projected onto others. Rewrite "
                        f"this bullet to state ONLY numbers the cited source "
                        f"actually contains; remove '{num}' from any "
                        f"citation that does not support it."
                    ),
                    "suggested_action": "rewrite",
                    "bullet_index": b.get("bullet_index"),
                    "section": b.get("section", ""),
                    "full_text": b.get("full_text", ""),
                    "citations": b.get("citations", []),
                })

    return issues[:5]


def _format_mapped_sources_for_critic(
    mapped: list[dict],
    limit: int = 30,
    include_depth_fields: bool = False,
) -> str:
    """Render mapped sources with their key findings so the critic can
    fact-check citations without re-reading original documents.

    When `include_depth_fields=True`, also renders mechanism / effect_size /
    population_setting / caveats — used by the depth critic so it can tell
    which sources have enough raw material to support a deep bullet.
    """
    blocks: list[str] = []
    for m in mapped[:limit]:
        sid = m.get("source_id")
        title = m.get("title", "")
        src_type = m.get("type", "")
        findings = m.get("key_findings") or []
        findings_text = "\n".join(f"    - {f}" for f in findings)
        evidence = (m.get("evidence") or "")[:400]
        lines = [
            f"[{sid}] ({src_type}) {title}",
            f"  Findings:\n{findings_text or '    (none)'}",
            f"  Evidence summary: {evidence or '(none)'}",
        ]
        if include_depth_fields:
            mechanism = (m.get("mechanism") or "").strip()
            effect_size = (m.get("effect_size") or "").strip()
            population = (m.get("population_setting") or "").strip()
            caveats = (m.get("caveats") or "").strip()
            lines.extend([
                f"  Mechanism: {mechanism or '(not stated)'}",
                f"  Effect size: {effect_size or '(not quantified)'}",
                f"  Population / setting: {population or '(not specified)'}",
                f"  Caveats: {caveats or '(none noted)'}",
            ])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) if blocks else "(no mapped sources)"


def _format_web_page_excerpts(
    sources: list[dict],
    web_page_texts: dict,
    per_source_limit: int = 600,
) -> str:
    """Short extracts from cited web sources so the concise critic can verify
    deflection and number extraction."""
    lines: list[str] = []
    for i, s in enumerate(sources, start=1):
        url = s.get("url", "")
        title = s.get("title", "")
        page_text = (web_page_texts or {}).get(url, "")[:per_source_limit].strip()
        snippet = (s.get("snippet") or "")[:300]
        lines.append(
            f"[{i}] {title}\n"
            f"  URL: {url}\n"
            f"  Snippet: {snippet}\n"
            f"  Page excerpt: {page_text or '(none)'}"
        )
    return "\n\n".join(lines) if lines else "(no cited sources)"


def run_coverage_critic(
    query: str,
    resolved_query: str,
    answer: str,
    sub_questions: list[str],
    mapped_sources: list[dict],
) -> dict:
    """Does the answer address every aspect of the question for which we have
    evidence? Flags genuine gaps where mapped sources discuss an aspect that
    the answer omitted. Does NOT flag gaps for evidence we don't have."""
    if not answer or not mapped_sources:
        return _passed_verdict("empty inputs")

    sub_q_text = "\n".join(f"  - {q}" for q in sub_questions) or "  (none)"
    mapped_text = _format_mapped_sources_for_critic(mapped_sources)
    effective_q = resolved_query.strip() or query

    prompt = COVERAGE_CRITIC_PROMPT.format(
        query=query,
        resolved_query=effective_q,
        sub_questions=sub_q_text,
        mapped_sources=mapped_text,
        answer=answer[:6000],
    )

    try:
        parsed = _call_critic(
            prompt,
            system_prompt=(
                "You are a strict but fair research-answer reviewer. "
                "Return valid JSON only."
            ),
            schema=_COVERAGE_SCHEMA,
            max_tokens=700,
        )
        if not isinstance(parsed, dict):
            return _passed_verdict("non-dict response")
        verdict_raw = str(parsed.get("verdict", "pass")).strip().lower()
        issues = _normalize_issues(parsed.get("issues"))
        coverage = max(0, min(10, _safe_int(parsed.get("coverage_score"), 10)))
        verdict = "needs_refinement" if (verdict_raw == "needs_refinement" and issues) else "pass"
        return {
            "verdict": verdict,
            "issues": issues,
            "coverage_score": coverage,
            "accuracy_score": 10,
            "reason": str(parsed.get("reason", ""))[:200],
        }
    except Exception as e:
        sys.stderr.write(f"[critic.coverage] failed: {e}\n")
        return _passed_verdict(f"exception: {e}")


def run_factcheck_critic(
    answer: str,
    mapped_sources: list[dict],
) -> dict:
    """For each cited claim, does the cited source's key_findings / evidence
    actually support it? Flags hallucinated numbers and mis-citations.

    Combines an LLM-based fact-checker with a deterministic cross-source
    duplicate-number detector. The deterministic check catches the specific
    hallucination pattern where one headline statistic (e.g. "28% lower
    risk") gets copy-pasted onto multiple sources' bullets.
    """
    if not answer or not mapped_sources:
        return _passed_verdict("empty inputs")

    duplicate_issues = _detect_cross_source_duplicate_numbers(answer, mapped_sources)

    mapped_text = _format_mapped_sources_for_critic(mapped_sources)

    prompt = FACTCHECK_CRITIC_PROMPT.format(
        mapped_sources=mapped_text,
        answer=answer[:6000],
    )

    try:
        parsed = _call_critic(
            prompt,
            system_prompt=(
                "You are a meticulous fact-checker. Only flag claims that are "
                "contradicted by or absent from the cited source. Return valid "
                "JSON only."
            ),
            schema=_ACCURACY_SCHEMA,
            max_tokens=700,
        )
        if not isinstance(parsed, dict):
            parsed = {}
        verdict_raw = str(parsed.get("verdict", "pass")).strip().lower()
        llm_issues = _normalize_issues(parsed.get("issues"))
        accuracy = max(0, min(10, _safe_int(parsed.get("accuracy_score"), 10)))
    except Exception as e:
        sys.stderr.write(f"[critic.factcheck] LLM call failed: {e}\n")
        sys.stderr.flush()
        verdict_raw = "pass"
        llm_issues = []
        accuracy = 10
        parsed = {}

    merged_issues: list[dict] = []
    seen: set[tuple] = set()
    for issue in (duplicate_issues + llm_issues):
        key = (
            issue.get("type", ""),
            issue.get("bullet_index") or 0,
            (issue.get("description", ""))[:60],
        )
        if key in seen:
            continue
        seen.add(key)
        merged_issues.append(issue)

    if duplicate_issues:
        verdict_raw = "needs_refinement"
        accuracy = min(accuracy, 5)
        sys.stderr.write(
            f"[critic.factcheck] deterministic duplicate-number "
            f"detector flagged {len(duplicate_issues)} issue(s)\n"
        )
        sys.stderr.flush()

    verdict = (
        "needs_refinement"
        if (verdict_raw == "needs_refinement" and merged_issues)
        else "pass"
    )
    return {
        "verdict": verdict,
        "issues": merged_issues,
        "coverage_score": 10,
        "accuracy_score": accuracy,
        "reason": str(parsed.get("reason", ""))[:200],
    }


def run_concise_critic(
    query: str,
    resolved_query: str,
    answer: str,
    sources: list[dict],
    web_page_texts: dict,
    query_type: str,
) -> dict:
    """Concise-path critic for simple_fact / realtime answers.

    Checks:
      (a) Does the answer contain a concrete number/value/fact?
      (b) Does it deflect ("visit site X directly")?
      (c) Does every inline `[N]` map to a source in the panel?
      (d) If query_type is realtime and the answer looks stale/generic,
          should we reclassify / re-search?
    """
    if not answer:
        return _passed_verdict("empty answer")

    cited_ids = {_safe_int(m) for m in _CITATION_RE.findall(answer)}
    panel_ids = {_safe_int(s.get("id")) for s in (sources or [])}
    orphan_citations = sorted(cited_ids - panel_ids)

    sources_text = _format_web_page_excerpts(sources or [], web_page_texts or {})
    effective_q = resolved_query.strip() or query

    prompt = CONCISE_CRITIC_PROMPT.format(
        query=query,
        resolved_query=effective_q,
        query_type=query_type,
        answer=answer[:2500],
        sources=sources_text,
        orphan_citations=str(orphan_citations) if orphan_citations else "[]",
    )

    try:
        parsed = _call_critic(
            prompt,
            system_prompt=(
                "You review short factual answers for deflection, missing "
                "numbers, and citation alignment. Return valid JSON only."
            ),
            schema=_ACCURACY_SCHEMA,
            max_tokens=500,
        )
        if not isinstance(parsed, dict):
            parsed = {}
        verdict_raw = str(parsed.get("verdict", "pass")).strip().lower()
        issues = _normalize_issues(parsed.get("issues"))
        accuracy = max(0, min(10, _safe_int(parsed.get("accuracy_score"), 10)))

        if orphan_citations and not any(
            i["type"] in ("unsupported_claim",) for i in issues
        ):
            issues.append({
                "type": "unsupported_claim",
                "description": (
                    f"Inline citations {orphan_citations} reference sources "
                    f"not present in the final panel. Remove them or add the "
                    f"missing sources."
                ),
                "suggested_action": "rewrite",
            })
            verdict_raw = "needs_refinement"

        verdict = "needs_refinement" if (verdict_raw == "needs_refinement" and issues) else "pass"
        return {
            "verdict": verdict,
            "issues": issues,
            "coverage_score": 10,
            "accuracy_score": accuracy,
            "reason": str(parsed.get("reason", ""))[:200],
        }
    except Exception as e:
        sys.stderr.write(f"[critic.concise] failed: {e}\n")
        return _passed_verdict(f"exception: {e}")


def run_depth_critic(
    query: str,
    answer: str,
    mapped_sources: list[dict],
    shallow_ratio_threshold: float = 0.30,
) -> dict:
    """Review the answer's bullet DEPTH: flags shallow label-style bullets
    that name a source without explaining mechanism, magnitude, or context
    when the underlying source has that material available.

    Combines a deterministic word-count check (fires when >=30% of body
    bullets are shallow and their cited sources have depth material) with
    the LLM-based critic, so depth regressions get caught even when the LLM
    is charitable.
    """
    if not answer or not mapped_sources:
        return _passed_verdict("empty inputs")

    any_depth_available = any(
        (m.get("mechanism") or "").strip()
        or (m.get("effect_size") or "").strip()
        or (m.get("population_setting") or "").strip()
        for m in mapped_sources
    )
    if not any_depth_available:
        return _passed_verdict("no source has depth fields")

    total_bullets, shallow_count, worst = _count_shallow_bullets(answer, mapped_sources)
    shallow_ratio = (shallow_count / total_bullets) if total_bullets else 0.0

    deterministic_issues: list[dict] = []
    if total_bullets >= 4 and shallow_ratio >= shallow_ratio_threshold:
        for off in worst[:8]:
            deterministic_issues.append({
                "type": "shallow_bullet",
                "description": (
                    f"Bullet {off['bullet_index']} in section "
                    f"'{off['section'] or '(unsectioned)'}' is shallow "
                    f"({off['word_count']} words, cites {off['citations']}) "
                    f"despite the cited source(s) having Mechanism / Effect "
                    f"size / Population-setting fields. Rewrite this bullet "
                    f"to 50-90 words weaving in (a) the specific intervention "
                    f"or claim, (b) the mechanism/causal chain, (c) a "
                    f"concrete magnitude or setting from the cited source, "
                    f"(d) a caveat if the source notes one. Use ONLY numbers "
                    f"that appear in the cited source's mapped fields."
                ),
                "suggested_action": "rewrite",
                "bullet_index": off["bullet_index"],
                "section": off["section"],
                "full_text": off["full_text"],
                "citations": off["citations"],
            })

    mapped_text = _format_mapped_sources_for_critic(
        mapped_sources, include_depth_fields=True
    )

    prompt = DEPTH_CRITIC_PROMPT.format(
        query=query,
        mapped_sources=mapped_text,
        answer=answer[:8000],
    )

    try:
        parsed = _call_critic(
            prompt,
            system_prompt=(
                "You review research answers for depth. Only flag bullets that "
                "are genuinely shallow relative to what the cited source offers. "
                "Return valid JSON only."
            ),
            schema=_ACCURACY_SCHEMA,
            max_tokens=900,
        )
        if not isinstance(parsed, dict):
            parsed = {}
        verdict_raw = str(parsed.get("verdict", "pass")).strip().lower()
        llm_issues = _normalize_issues(parsed.get("issues"))
        llm_issues = [i for i in llm_issues if i.get("type") == "shallow_bullet"]
        accuracy = max(0, min(10, _safe_int(parsed.get("accuracy_score"), 10)))
    except Exception as e:
        sys.stderr.write(f"[critic.depth] LLM call failed: {e}\n")
        sys.stderr.flush()
        verdict_raw = "pass"
        llm_issues = []
        accuracy = 10
        parsed = {}

    merged_issues: list[dict] = []
    seen: set[tuple] = set()
    for issue in (deterministic_issues + llm_issues):
        key = (
            issue.get("type", ""),
            issue.get("bullet_index") or 0,
            (issue.get("description", ""))[:60],
        )
        if key in seen:
            continue
        seen.add(key)
        merged_issues.append(issue)

    if deterministic_issues:
        verdict_raw = "needs_refinement"
        accuracy = min(accuracy, 6)
        sys.stderr.write(
            f"[critic.depth] deterministic shallow-bullet detector "
            f"flagged {shallow_count}/{total_bullets} bullets\n"
        )
        sys.stderr.flush()

    verdict = (
        "needs_refinement"
        if (verdict_raw == "needs_refinement" and merged_issues)
        else "pass"
    )
    return {
        "verdict": verdict,
        "issues": merged_issues,
        "coverage_score": 10,
        "accuracy_score": accuracy,
        "reason": str(parsed.get("reason", ""))[:200],
    }


def combine_verdicts(verdicts: list[dict]) -> dict:
    """Merge parallel critic outputs into one verdict + deduped issue list.

    Verdict is `needs_refinement` if ANY critic says so. Issues are
    deduplicated by (type, description[:80]) to avoid repeated near-duplicates.
    Scores are the min across critics so bad news dominates.
    """
    if not verdicts:
        return _passed_verdict("no critics ran")

    seen: set[tuple[str, str]] = set()
    merged_issues: list[dict] = []
    needs_refinement = False
    coverage = 10
    accuracy = 10
    reasons: list[str] = []

    for v in verdicts:
        if not isinstance(v, dict):
            continue
        if v.get("verdict") == "needs_refinement":
            needs_refinement = True
        coverage = min(coverage, _safe_int(v.get("coverage_score"), 10))
        accuracy = min(accuracy, _safe_int(v.get("accuracy_score"), 10))
        for issue in v.get("issues", []) or []:
            key = (
                issue.get("type", ""),
                issue.get("bullet_index") or 0,
                (issue.get("description", ""))[:80],
            )
            if key in seen:
                continue
            seen.add(key)
            merged_issues.append(issue)
        if v.get("reason"):
            reasons.append(str(v.get("reason")))

    verdict_str = "needs_refinement" if (needs_refinement and merged_issues) else "pass"
    return {
        "verdict": verdict_str,
        "issues": merged_issues,
        "coverage_score": coverage,
        "accuracy_score": accuracy,
        "reason": " | ".join(reasons)[:400],
    }


def run_research_critics(
    query: str,
    resolved_query: str,
    answer: str,
    sub_questions: list[str],
    mapped_sources: list[dict],
) -> dict:
    """Run coverage + factcheck + depth critics in parallel and merge."""
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        coverage_fut = pool.submit(
            run_coverage_critic,
            query,
            resolved_query,
            answer,
            sub_questions,
            mapped_sources,
        )
        factcheck_fut = pool.submit(
            run_factcheck_critic,
            answer,
            mapped_sources,
        )
        depth_fut = pool.submit(
            run_depth_critic,
            query,
            answer,
            mapped_sources,
        )
        coverage_v = coverage_fut.result()
        factcheck_v = factcheck_fut.result()
        depth_v = depth_fut.result()

    merged = combine_verdicts([coverage_v, factcheck_v, depth_v])
    elapsed = int((time.time() - t0) * 1000)
    merged["elapsed_ms"] = elapsed
    sys.stderr.write(
        f"[critic.research] coverage={coverage_v.get('verdict')} "
        f"factcheck={factcheck_v.get('verdict')} depth={depth_v.get('verdict')} "
        f"merged={merged.get('verdict')} elapsed_ms={elapsed}\n"
    )
    sys.stderr.flush()
    return merged
