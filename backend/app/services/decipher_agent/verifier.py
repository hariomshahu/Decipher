"""
Verifier node — Phase 2 of the role-based redesign.

The Verifier replaces the old `critic` with five parallel quality checks:

    1. intent_fit   — does the answer actually address intent_plan.intent /
                      resolved_query / answer_style? Catches the class of
                      failures where the Planner said "research scope reset
                      to broad proposal" but the Writer produced a narrow
                      follow-up answer.
    2. coverage     — reuses run_coverage_critic. Genuine gaps where the
                      evidence supports a dimension the answer omitted.
    3. depth        — reuses run_depth_critic. Shallow bullets when the
                      source has richer mechanism/magnitude/caveat fields.
    4. factcheck    — reuses run_factcheck_critic. Unsupported claims and
                      cross-source duplicate-number hallucinations.
    5. novelty      — cheap deterministic + LLM check. If the current
                      answer materially overlaps with
                      conversation_memory.prior_answer_summary without
                      adding new framing or material, flag it so the
                      writer can suppress the restatement.

All five checks feed into a single `verification_report`:

    {
      "verdict": "pass" | "needs_refinement",
      "per_dimension": {
          "intent_fit":  {verdict, issues, score, reason},
          "coverage":    {...},
          "depth":       {...},
          "factcheck":   {...},
          "novelty":     {...},
      },
      "issues": [...merged deduped...],
      "suggested_route": "pass" | "re_plan" | "re_research" | "re_write",
      "elapsed_ms": int,
    }

Routing policy (first match wins):

    - intent_fit failed          -> re_plan
    - coverage gap with
      search_web:/search_kb:
      action on an issue         -> re_research
    - anything else failed       -> re_write
    - all passed                 -> pass

Fail-open everywhere: any exception in any dimension returns a pass for
that dimension so the user is never blocked.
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
from app.services.decipher_agent.critic import (
    _passed_verdict,
    _normalize_issues,
    _safe_int,
    _iter_body_bullets,
    _BOTTOM_LINE_HEADING_RE,
    _SECTION_HEADING_RE,
    _BULLET_LINE_RE,
    _CITATION_RE,
    run_coverage_critic,
    run_depth_critic,
    run_factcheck_critic,
    run_concise_critic,
)


_INTENT_FIT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "needs_refinement"]},
        "score": {"type": "integer", "minimum": 0, "maximum": 10},
        "reason": {"type": "string"},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "description": {"type": "string"},
                    "suggested_action": {"type": "string"},
                },
                "required": ["type", "description"],
            },
        },
    },
    "required": ["verdict", "issues"],
}


_NOVELTY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "needs_refinement"]},
        "score": {"type": "integer", "minimum": 0, "maximum": 10},
        "reason": {"type": "string"},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "description": {"type": "string"},
                    "suggested_action": {"type": "string"},
                },
                "required": ["type", "description"],
            },
        },
    },
    "required": ["verdict", "issues"],
}


def _call_verifier_structured(
    prompt: str,
    schema: dict,
    system_prompt: str,
    max_tokens: int,
    temperature: float = 0.1,
) -> dict:
    """Verifier-side wrapper that mirrors ``critic._call_critic``.
    Picks the structured tool-calling path when the env flag is on.
    """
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
                f"[verifier] structured path failed; falling back: {e}\n"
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


MAX_REFINEMENT_CYCLES = 2


_INTENT_FIT_PROMPT = """You are reviewing whether an assistant answer actually matches the user's INTENT and SCOPE as understood by our Planner.

The Planner produced this IntentPlan:
  intent:            {intent}
  scope_signal:      {scope_signal}
  resolved_query:    {resolved_query}
  answer_style:      {answer_style}

The user's raw query was:
  {query}

The first research question that anchors the conversation was:
  {first_research_question}

The assistant's answer (may be truncated):
---
{answer}
---

Your job: return a strict JSON object
{{
  "verdict":        "pass" | "needs_refinement",
  "score":          0-10,
  "reason":         "<=30 words",
  "issues":         [{{ "type": "intent_mismatch" | "scope_mismatch" | "style_mismatch",
                         "description": "<=40 words of what is wrong",
                         "suggested_action": "re_plan" }}]
}}

Rules:
- Flag intent_mismatch only if the answer addresses a DIFFERENT question than the resolved_query (e.g. user asked for a proposal of interventions but the answer is a case study of ONE intervention, or vice versa).
- Flag scope_mismatch only if scope_signal says "reset" or "broaden" but the answer is narrow, OR scope_signal says "narrow" but the answer is broad.
- Flag style_mismatch only if answer_style asks for a concise answer but the output is a long multi-section research write-up (or the reverse).
- Be STRICT about scope_signal=reset: if the first_research_question asked about a broad topic and the answer is still scoped to the last sub-topic, that IS a scope_mismatch — that is the primary failure mode we are trying to catch.
- Return pass with empty issues if intent and scope roughly match, even if the answer could be improved in other ways (coverage / depth are separate checks).

Return valid JSON only.
"""


_NOVELTY_PROMPT = """You are checking whether a new assistant answer materially RESTATES the prior answer without adding new information — a common failure mode when the user asked a follow-up but the writer re-served the same content.

Prior answer summary (from conversation memory):
---
{prior_answer_summary}
---

Current user query:
  {query}

Current answer (may be truncated):
---
{answer}
---

Return strict JSON:
{{
  "verdict":      "pass" | "needs_refinement",
  "score":        0-10,
  "reason":       "<=25 words",
  "issues":       [{{ "type": "restatement",
                       "description": "<=40 words on what overlaps and what's missing",
                       "suggested_action": "rewrite" }}]
}}

Rules:
- If the current answer is >=60% overlap in claims/figures/bullets with the prior summary AND the query asked for new/different information (e.g. "tell me more", "any other factors", "what about X"), flag restatement.
- If the prior_answer_summary is empty or very short, return pass.
- If the new answer clearly introduces new dimensions / new sources / new framing, return pass even if some context is repeated.
- Small restatements (e.g. a one-line recap at the top) are fine.
"""


_WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9\-]{3,}")


def _token_bag(text: str, limit: int = 1200) -> set[str]:
    """Lowercased content-word bag for cheap Jaccard overlap on novelty."""
    if not text:
        return set()
    tokens = _WORD_RE.findall(text.lower())[:limit]
    stop = {
        "that", "this", "with", "from", "have", "been", "were", "they",
        "these", "those", "there", "their", "which", "while", "where",
        "also", "about", "into", "such", "than", "then", "them", "some",
        "more", "most", "only", "other", "like", "just", "over", "under",
        "when", "what", "will", "would", "could", "should", "many", "much",
    }
    return {t for t in tokens if t not in stop and len(t) > 3}


def _deterministic_novelty(prior_summary: str, answer: str) -> float:
    """Jaccard overlap on content-word bags. Returns 0.0 if either side is
    too small to compute reliably."""
    a = _token_bag(answer)
    b = _token_bag(prior_summary)
    if len(a) < 30 or len(b) < 30:
        return 0.0
    inter = a & b
    union = a | b
    if not union:
        return 0.0
    return len(inter) / len(union)


def _jaccard_tokens(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = a & b
    union = a | b
    if not union:
        return 0.0
    return len(inter) / len(union)


def _extract_lead_paragraph(answer: str) -> str:
    """First non-heading prose chunk before any `## ` section. Returns the
    joined text or "" if the answer begins with a heading."""
    lines = answer.split("\n")
    buf: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if buf:
                break
            continue
        if _SECTION_HEADING_RE.match(line):
            break
        if _BULLET_LINE_RE.match(line):
            break
        buf.append(stripped)
    return " ".join(buf)


def _iter_bottom_line_bullets(answer: str):
    """Yield (bullet_index, text, citations) for bullets that live UNDER a
    Bottom line / Summary / Key takeaways heading. Numbers bullets in the
    same global sequence used by `_iter_body_bullets` so bullet_index is
    consistent across surgical rewrites.
    """
    in_bottom_line = False
    bullet_idx = 0
    for line in answer.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        heading_match = _SECTION_HEADING_RE.match(line)
        if heading_match:
            in_bottom_line = bool(_BOTTOM_LINE_HEADING_RE.match(line))
            continue
        bullet_match = _BULLET_LINE_RE.match(line)
        if not bullet_match:
            continue
        bullet_idx += 1
        if not in_bottom_line:
            continue
        text = bullet_match.group(1).strip()
        citations = [int(m) for m in _CITATION_RE.findall(text)]
        yield bullet_idx, text, citations


def _intra_answer_restatement(
    answer: str,
    overlap_threshold: float = 0.55,
) -> list[dict]:
    """Deterministic intra-answer novelty check.

    Flags:
      - The lead paragraph restating the first 1-2 body bullets of the
        first section.
      - A Bottom line bullet that overlaps too heavily with the bullets
        of a single body section (i.e. pure recap instead of synthesis).

    Each emitted issue carries bullet_index + full_text + section so the
    surgical rewriter can target it directly.
    """
    if not answer:
        return []

    body_by_section: dict[str, list[tuple[int, str, list[int]]]] = {}
    all_body_bullets: list[tuple[int, str, str, list[int]]] = []
    first_section_name: str | None = None
    for bidx, section, text, citations in _iter_body_bullets(answer):
        if first_section_name is None and section:
            first_section_name = section
        body_by_section.setdefault(section, []).append((bidx, text, citations))
        all_body_bullets.append((bidx, section, text, citations))

    issues: list[dict] = []

    lead = _extract_lead_paragraph(answer)
    if lead and first_section_name and len(lead.split()) >= 15:
        lead_bag = _token_bag(lead)
        first_sec_bullets = body_by_section.get(first_section_name, [])[:2]
        for bidx, text, citations in first_sec_bullets:
            overlap = _jaccard_tokens(lead_bag, _token_bag(text))
            if overlap >= overlap_threshold:
                issues.append({
                    "type": "restatement",
                    "description": (
                        f"Lead paragraph overlaps {int(overlap * 100)}% with "
                        f"bullet {bidx} of section '{first_section_name}'. "
                        f"The lead should frame the problem with ONE concrete "
                        f"stat, not preview the first bullet. Rewrite this "
                        f"bullet so it introduces material not already in "
                        f"the lead."
                    ),
                    "suggested_action": "rewrite",
                    "bullet_index": bidx,
                    "section": first_section_name,
                    "full_text": text,
                    "citations": citations,
                })
                break

    if body_by_section:
        section_bags = {
            name: _token_bag(" ".join(b[1] for b in bullets))
            for name, bullets in body_by_section.items()
            if bullets
        }
        for bidx, text, citations in _iter_bottom_line_bullets(answer):
            bag = _token_bag(text)
            if len(bag) < 5:
                continue
            best: tuple[float, str] = (0.0, "")
            for name, sec_bag in section_bags.items():
                if not sec_bag:
                    continue
                # Containment: what fraction of the bottom-line bullet's
                # content-words already appear in this section? This
                # catches recaps (bullet is a subset of a section) better
                # than Jaccard, which penalizes size differences.
                containment = len(bag & sec_bag) / len(bag)
                if containment > best[0]:
                    best = (containment, name)
            cit_sections: set[str] = set()
            for cid in citations:
                for name, bullets in body_by_section.items():
                    for _, _t, bc in bullets:
                        if cid in bc:
                            cit_sections.add(name)
                            break
            is_single_section_cite = len(cit_sections) < 2
            if best[0] >= 0.70 and is_single_section_cite:
                issues.append({
                    "type": "restatement",
                    "description": (
                        f"Bottom line bullet {bidx} is {int(best[0] * 100)}% "
                        f"overlap with body section '{best[1]}' and cites "
                        f"sources from fewer than 2 sections "
                        f"({sorted(cit_sections) or 'none'}). A Bottom line "
                        f"bullet must SYNTHESIZE across sections — rewrite "
                        f"it to draw a conclusion that only makes sense when "
                        f"combining evidence from ≥2 sections."
                    ),
                    "suggested_action": "rewrite",
                    "bullet_index": bidx,
                    "section": "Bottom line",
                    "full_text": text,
                    "citations": citations,
                })

    return issues


def run_intent_fit_check(
    query: str,
    answer: str,
    intent_plan: dict,
    conversation_memory: dict,
) -> dict:
    """LLM check: does the answer serve the planned intent + scope + style?"""
    if not answer or not intent_plan:
        return _passed_verdict("empty inputs")

    prompt = _INTENT_FIT_PROMPT.format(
        intent=intent_plan.get("intent", ""),
        scope_signal=intent_plan.get("scope_signal", ""),
        resolved_query=(intent_plan.get("resolved_query") or query)[:500],
        answer_style=intent_plan.get("answer_style", ""),
        query=query[:400],
        first_research_question=(
            (conversation_memory or {}).get("first_research_question") or ""
        )[:300],
        answer=answer[:5000],
    )

    try:
        parsed = _call_verifier_structured(
            prompt,
            schema=_INTENT_FIT_SCHEMA,
            system_prompt=(
                "You are a strict intent/scope reviewer. Return valid JSON only."
            ),
            max_tokens=450,
        )
        if not isinstance(parsed, dict):
            return _passed_verdict("non-dict response")
        verdict_raw = str(parsed.get("verdict", "pass")).strip().lower()
        issues_raw = parsed.get("issues") or []
        issues: list[dict] = []
        for item in issues_raw if isinstance(issues_raw, list) else []:
            if not isinstance(item, dict):
                continue
            itype = str(item.get("type", "")).strip().lower()
            if itype not in ("intent_mismatch", "scope_mismatch", "style_mismatch"):
                continue
            desc = str(item.get("description", "")).strip()[:400]
            if not desc:
                continue
            issues.append({
                "type": itype,
                "description": desc,
                "suggested_action": "re_plan",
            })
        score = max(0, min(10, _safe_int(parsed.get("score"), 10)))
        verdict = "needs_refinement" if (verdict_raw == "needs_refinement" and issues) else "pass"
        return {
            "verdict": verdict,
            "issues": issues,
            "score": score,
            "reason": str(parsed.get("reason", ""))[:200],
        }
    except Exception as e:
        sys.stderr.write(f"[verifier.intent_fit] failed: {e}\n")
        sys.stderr.flush()
        return _passed_verdict(f"exception: {e}")


def run_novelty_check(
    query: str,
    answer: str,
    conversation_memory: dict,
) -> dict:
    """Novelty check.

    Combines:
      - Deterministic intra-answer restatement (lead-vs-first-bullet,
        Bottom-line-as-recap). Emits per-bullet issues with bullet_index
        so the surgical rewriter can repair them.
      - Prior-turn deterministic Jaccard gate + LLM restatement check.
    """
    intra_issues = _intra_answer_restatement(answer)

    prior_summary = (conversation_memory or {}).get("prior_answer_summary") or ""

    llm_issues: list[dict] = []
    llm_score = 10
    llm_reason = ""
    overlap = 0.0

    if answer and prior_summary and len(prior_summary) >= 80:
        overlap = _deterministic_novelty(prior_summary, answer)
        if overlap >= 0.25:
            prompt = _NOVELTY_PROMPT.format(
                prior_answer_summary=prior_summary[:1500],
                query=query[:300],
                answer=answer[:4000],
            )
            try:
                parsed = _call_verifier_structured(
                    prompt,
                    schema=_NOVELTY_SCHEMA,
                    system_prompt=(
                        "You check whether a new answer mostly restates a prior "
                        "answer. Return valid JSON only."
                    ),
                    max_tokens=350,
                )
                if not isinstance(parsed, dict):
                    parsed = {}
                verdict_raw = str(parsed.get("verdict", "pass")).strip().lower()
                issues_raw = parsed.get("issues") or []
                for item in issues_raw if isinstance(issues_raw, list) else []:
                    if not isinstance(item, dict):
                        continue
                    if str(item.get("type", "")).strip().lower() != "restatement":
                        continue
                    desc = str(item.get("description", "")).strip()[:400]
                    if not desc:
                        continue
                    llm_issues.append({
                        "type": "restatement",
                        "description": desc,
                        "suggested_action": "rewrite",
                    })
                if verdict_raw != "needs_refinement":
                    llm_issues = []
                llm_score = max(0, min(10, _safe_int(parsed.get("score"), 10)))
                llm_reason = str(parsed.get("reason", ""))[:200]
            except Exception as e:
                sys.stderr.write(f"[verifier.novelty] LLM failed: {e}\n")
                sys.stderr.flush()

    merged_issues: list[dict] = []
    seen: set[tuple] = set()
    for issue in (intra_issues + llm_issues):
        key = (
            issue.get("type", ""),
            issue.get("bullet_index") or 0,
            (issue.get("description", ""))[:80],
        )
        if key in seen:
            continue
        seen.add(key)
        merged_issues.append(issue)

    if intra_issues:
        sys.stderr.write(
            f"[verifier.novelty] intra-answer flagged "
            f"{len(intra_issues)} bullet(s)\n"
        )
        sys.stderr.flush()

    verdict = "needs_refinement" if merged_issues else "pass"
    score = min(llm_score, 6 if intra_issues else 10)
    reason = llm_reason or (
        f"intra={len(intra_issues)} prior_overlap={overlap:.2f}"
    )
    return {
        "verdict": verdict,
        "issues": merged_issues,
        "score": score,
        "reason": reason[:200],
    }


def _derive_suggested_route(per_dim: dict, merged_issues: list[dict]) -> str:
    """Pick ONE action for the router based on per-dimension verdicts.

    Priority:
      1. intent_fit failed           -> re_plan (scope/intent wrong)
      2. coverage issue that asks
         for more evidence            -> re_research
      3. anything else failed         -> re_write
      4. all pass                     -> pass
    """
    intent_v = per_dim.get("intent_fit", {}).get("verdict", "pass")
    if intent_v == "needs_refinement":
        return "re_plan"

    coverage_v = per_dim.get("coverage", {})
    if coverage_v.get("verdict") == "needs_refinement":
        coverage_actions = [
            str(i.get("suggested_action", ""))
            for i in (coverage_v.get("issues") or [])
        ]
        if any(a.startswith(("search_web:", "search_kb:")) for a in coverage_actions):
            return "re_research"

    for i in merged_issues:
        action = str(i.get("suggested_action", ""))
        if action.startswith(("search_web:", "search_kb:")):
            return "re_research"

    any_failure = any(
        d.get("verdict") == "needs_refinement"
        for d in per_dim.values()
        if isinstance(d, dict)
    )
    if any_failure:
        return "re_write"

    return "pass"


def run_verifier(
    query: str,
    resolved_query: str,
    answer: str,
    sub_questions: list[str],
    mapped_sources: list[dict],
    intent_plan: dict,
    conversation_memory: dict,
    sources: list[dict] | None = None,
    web_page_texts: dict | None = None,
    query_type: str = "research",
) -> dict:
    """Run the five checks in parallel and assemble the verification_report."""
    if not answer:
        return {
            "verdict": "pass",
            "per_dimension": {},
            "issues": [],
            "suggested_route": "pass",
            "reason": "empty answer",
            "elapsed_ms": 0,
        }

    t0 = time.time()
    per_dim: dict[str, dict] = {}

    if query_type == "conversational":
        per_dim["intent_fit"] = run_intent_fit_check(
            query, answer, intent_plan, conversation_memory
        )
        elapsed = int((time.time() - t0) * 1000)
        merged = _assemble_report(per_dim, elapsed)
        return merged

    if query_type in ("simple_fact", "realtime"):
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            intent_fut = pool.submit(
                run_intent_fit_check, query, answer, intent_plan, conversation_memory
            )
            concise_fut = pool.submit(
                run_concise_critic,
                query,
                resolved_query,
                answer,
                sources or [],
                web_page_texts or {},
                query_type,
            )
            novelty_fut = pool.submit(
                run_novelty_check, query, answer, conversation_memory
            )
            per_dim["intent_fit"] = intent_fut.result()
            concise_v = concise_fut.result()
            per_dim["coverage"] = {
                "verdict": concise_v.get("verdict", "pass"),
                "issues": concise_v.get("issues", []) or [],
                "score": concise_v.get("accuracy_score", 10),
                "reason": concise_v.get("reason", ""),
            }
            per_dim["novelty"] = novelty_fut.result()
        elapsed = int((time.time() - t0) * 1000)
        return _assemble_report(per_dim, elapsed)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        intent_fut = pool.submit(
            run_intent_fit_check, query, answer, intent_plan, conversation_memory
        )
        coverage_fut = pool.submit(
            run_coverage_critic,
            query, resolved_query, answer, sub_questions, mapped_sources,
        )
        depth_fut = pool.submit(
            run_depth_critic, query, answer, mapped_sources,
        )
        factcheck_fut = pool.submit(
            run_factcheck_critic, answer, mapped_sources,
        )
        novelty_fut = pool.submit(
            run_novelty_check, query, answer, conversation_memory,
        )

        per_dim["intent_fit"] = intent_fut.result()
        coverage_v = coverage_fut.result()
        depth_v = depth_fut.result()
        factcheck_v = factcheck_fut.result()
        per_dim["novelty"] = novelty_fut.result()

        per_dim["coverage"] = {
            "verdict": coverage_v.get("verdict", "pass"),
            "issues": coverage_v.get("issues", []) or [],
            "score": coverage_v.get("coverage_score", 10),
            "reason": coverage_v.get("reason", ""),
        }
        per_dim["depth"] = {
            "verdict": depth_v.get("verdict", "pass"),
            "issues": depth_v.get("issues", []) or [],
            "score": depth_v.get("accuracy_score", 10),
            "reason": depth_v.get("reason", ""),
        }
        per_dim["factcheck"] = {
            "verdict": factcheck_v.get("verdict", "pass"),
            "issues": factcheck_v.get("issues", []) or [],
            "score": factcheck_v.get("accuracy_score", 10),
            "reason": factcheck_v.get("reason", ""),
        }

    elapsed = int((time.time() - t0) * 1000)
    return _assemble_report(per_dim, elapsed)


def _assemble_report(per_dim: dict, elapsed_ms: int) -> dict:
    """Merge per-dimension results into the final verification_report."""
    merged_issues: list[dict] = []
    seen: set[tuple] = set()
    any_fail = False

    for dim_name in ("intent_fit", "coverage", "depth", "factcheck", "novelty"):
        dim = per_dim.get(dim_name)
        if not isinstance(dim, dict):
            continue
        if dim.get("verdict") == "needs_refinement":
            any_fail = True
        for issue in dim.get("issues", []) or []:
            if not isinstance(issue, dict):
                continue
            key = (
                issue.get("type", ""),
                issue.get("bullet_index") or 0,
                (issue.get("description", ""))[:80],
            )
            if key in seen:
                continue
            seen.add(key)
            enriched = dict(issue)
            enriched["dimension"] = dim_name
            merged_issues.append(enriched)

    verdict = "needs_refinement" if (any_fail and merged_issues) else "pass"
    suggested_route = _derive_suggested_route(per_dim, merged_issues) if verdict == "needs_refinement" else "pass"

    report = {
        "verdict": verdict,
        "per_dimension": per_dim,
        "issues": merged_issues,
        "suggested_route": suggested_route,
        "elapsed_ms": elapsed_ms,
    }

    sys.stderr.write(
        "[verifier] "
        f"intent_fit={per_dim.get('intent_fit', {}).get('verdict', '-')} "
        f"coverage={per_dim.get('coverage', {}).get('verdict', '-')} "
        f"depth={per_dim.get('depth', {}).get('verdict', '-')} "
        f"factcheck={per_dim.get('factcheck', {}).get('verdict', '-')} "
        f"novelty={per_dim.get('novelty', {}).get('verdict', '-')} "
        f"merged={verdict} route={suggested_route} "
        f"issues={len(merged_issues)} elapsed_ms={elapsed_ms}\n"
    )
    sys.stderr.flush()

    return report


def verifier_node(state) -> dict:
    """LangGraph node wrapper. Runs the verifier, writes
    `verification_report` to state, and projects it into the legacy
    `critic_*` fields so downstream nodes (agent_node refinement loop,
    synthesis rewrite prompt) stay compatible until Phase 3/4 land.
    """
    answer = state.get("answer", "") or ""
    query = state.get("query", "") or ""
    query_type = state.get("query_type", "") or ""
    intent_plan = state.get("intent_plan", {}) or {}
    conversation_memory = state.get("conversation_memory", {}) or {}
    cycles = int(state.get("refinement_cycles", 0) or 0)
    history = list(state.get("critic_history", []) or [])
    events: list[dict] = []

    if not answer or query_type == "conversational":
        empty = {
            "verdict": "pass",
            "per_dimension": {},
            "issues": [],
            "suggested_route": "pass",
            "elapsed_ms": 0,
            "reason": "skipped",
        }
        return {
            "verification_report": empty,
            "critic_verdict": "pass",
            "critic_issues": [],
            "critic_history": history,
            "pending_events": events,
        }

    if cycles >= MAX_REFINEMENT_CYCLES:
        sys.stderr.write(
            f"[verifier] budget exhausted, forcing pass "
            f"(query_type={query_type} cycle={cycles}/{MAX_REFINEMENT_CYCLES})\n"
        )
        sys.stderr.flush()
        events.append({
            "type": "status",
            "message": "Refinement budget reached — finalizing answer.",
        })
        budget_report = {
            "verdict": "pass",
            "per_dimension": {},
            "issues": [],
            "suggested_route": "pass",
            "elapsed_ms": 0,
            "reason": "budget_exhausted",
        }
        history.append({
            "cycle": cycles,
            "verdict": "pass",
            "reason": "budget_exhausted",
            "issues": [],
        })
        return {
            "verification_report": budget_report,
            "critic_verdict": "pass",
            "critic_issues": [],
            "critic_history": history,
            "pending_events": events,
        }

    events.append({"type": "status", "message": "Reviewing answer quality..."})

    try:
        report = run_verifier(
            query=query,
            resolved_query=state.get("resolved_query", "") or intent_plan.get("resolved_query", "") or query,
            answer=answer,
            sub_questions=state.get("sub_questions", []) or [],
            mapped_sources=state.get("mapped_sources", []) or [],
            intent_plan=intent_plan,
            conversation_memory=conversation_memory,
            sources=state.get("sources", []) or [],
            web_page_texts=state.get("web_page_texts", {}) or {},
            query_type=query_type,
        )
    except Exception as e:
        sys.stderr.write(f"[verifier] run failed, defaulting to pass: {e}\n")
        sys.stderr.flush()
        report = {
            "verdict": "pass",
            "per_dimension": {},
            "issues": [],
            "suggested_route": "pass",
            "reason": f"exception: {e}",
            "elapsed_ms": 0,
        }

    verdict = report.get("verdict", "pass")
    issues = report.get("issues", []) or []
    route = report.get("suggested_route", "pass")

    # Guard against useless re_research loops. If the researcher already
    # declared coverage sufficient (gaps=0, sufficient_overall=True) but the
    # coverage critic (LLM) pessimistically asked for more search, another
    # researcher pass will come back with the same evidence and we will just
    # burn our refinement budget. Downgrade to re_write so the surgical
    # rewriter gets a chance to fix the actual quality issues (shallow
    # bullets, duplicate numbers, restatements) the writer can address
    # without new evidence.
    if route == "re_research":
        coverage_matrix = state.get("coverage_matrix", {}) or {}
        researcher_sufficient = bool(coverage_matrix.get("sufficient_overall"))
        researcher_gaps = coverage_matrix.get("gaps") or []
        prior_routes = [
            h.get("suggested_route") for h in history
            if isinstance(h, dict)
        ]
        already_re_researched = "re_research" in prior_routes
        if researcher_sufficient and not researcher_gaps:
            sys.stderr.write(
                "[verifier] downgrading re_research -> re_write "
                "(researcher reports sufficient_overall=True gaps=0)\n"
            )
            sys.stderr.flush()
            route = "re_write"
            report["suggested_route"] = "re_write"
            report["route_downgrade_reason"] = (
                "researcher_sufficient_no_gaps"
            )
        elif already_re_researched:
            sys.stderr.write(
                "[verifier] downgrading re_research -> re_write "
                "(already re_researched once; breaking loop)\n"
            )
            sys.stderr.flush()
            route = "re_write"
            report["suggested_route"] = "re_write"
            report["route_downgrade_reason"] = "already_re_researched"

    history.append({
        "cycle": cycles,
        "verdict": verdict,
        "suggested_route": route,
        "issues": issues,
        "per_dimension": {
            k: {
                "verdict": v.get("verdict", "pass"),
                "score": v.get("score", 10),
            }
            for k, v in (report.get("per_dimension") or {}).items()
            if isinstance(v, dict)
        },
    })

    if verdict == "pass":
        events.append({
            "type": "status",
            "message": "Answer approved — generating suggested follow-ups...",
        })
        return {
            "verification_report": report,
            "critic_verdict": "pass",
            "critic_issues": [],
            "critic_history": history,
            "pending_events": events,
        }

    next_cycle = cycles + 1
    pretty_route = {
        "re_plan": "re-planning intent",
        "re_research": "targeted re-search",
        "re_write": "rewriting",
    }.get(route, "refining")
    events.append({
        "type": "status",
        "message": (
            f"Found {len(issues)} issue(s) — {pretty_route} "
            f"(cycle {next_cycle}/{MAX_REFINEMENT_CYCLES})"
        ),
    })

    legacy_issues: list[dict] = []
    for issue in issues:
        itype = issue.get("type", "")
        legacy_type = itype
        if itype in ("intent_mismatch", "scope_mismatch", "style_mismatch"):
            legacy_type = "wrong_classification"
        elif itype == "restatement":
            legacy_type = "shallow_bullet"
        legacy = {
            "type": legacy_type,
            "description": issue.get("description", ""),
            "suggested_action": issue.get("suggested_action", "rewrite"),
        }
        # Preserve locator fields so the surgical rewriter can target this
        # specific bullet. The writer's _normalize_issues accepts them.
        for key in ("bullet_index", "section", "full_text", "citations"):
            if key in issue and issue[key] not in (None, ""):
                legacy[key] = issue[key]
        legacy_issues.append(legacy)

    return {
        "verification_report": report,
        "critic_verdict": "needs_refinement",
        "critic_issues": legacy_issues,
        "critic_history": history,
        "refinement_cycles": next_cycle,
        "pending_events": events,
    }


def route_verifier(state) -> str:
    """Conditional edge after the verifier. Single combined refinement budget
    is enforced inside verifier_node — by the time we get here, any
    `needs_refinement` verdict is still within budget.

    Route names map to existing graph nodes:
      - pass         -> followups
      - re_plan      -> planner    (only if USE_NEW_PLANNER is on; graph
                                    will fall back to agent otherwise)
      - re_research  -> agent      (ReAct loop picks up new evidence)
      - re_write     -> synthesize (rewrite using existing evidence)
    """
    report = state.get("verification_report", {}) or {}
    verdict = report.get("verdict", "pass")
    if verdict != "needs_refinement":
        return "followups"

    route = report.get("suggested_route", "pass")
    if route == "re_plan":
        return "re_plan"
    if route == "re_research":
        return "re_research"
    if route == "re_write":
        return "re_write"
    return "followups"
