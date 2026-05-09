"""
Synthesis sub-graph for the Decipher Agent.

Runs AFTER the ReAct loop has gathered tool results. Takes everything the
agent retrieved (KB chunks, web search results, auto-deep-read analyses,
auto-web-page analyses) and produces a comprehensive final answer with
inline citations covering every relevant source.

Four stages:
  1. Decompose  -- one Nova call, produces 3-5 sub-questions
  2. Diversify  -- pure Python per-doc cap so top 20+ unique docs are kept
  3. Map        -- parallel Nova calls, one per unique source (~20-25)
  4. Reduce     -- one Nova call, writes sections with inline [N] citations
  5. Enrich     -- 0 or 1 Nova call to inline-cite any uncited relevant sources
"""

from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.services.decipher_agent.citation_validator import (
    validate_grounded_citations,
)
from app.services.decipher_agent.state import DecipherAgentState
from app.services.llm import call_nova_pro, parse_json_response


MAX_KB_DOCS = 20
MAX_WEB_SOURCES = 8
PER_DOC_CHUNK_CAP = 3
MAP_WORKERS = 6
MAP_MAX_TOKENS = 900
REDUCE_MAX_TOKENS = 5000
ENRICH_MAX_TOKENS = 4500
DECOMPOSE_MAX_TOKENS = 400
REDUCE_FALLBACK_MAX_TOKENS = 4000
MAP_CHUNK_TEXT_LIMIT = 8000
MAP_DEEP_TEXT_LIMIT = 12000


_CITATION_RE = re.compile(r"\[(\d+)\]")
_CITATION_CLUMP_RE = re.compile(r"(?:\[\d+\]){3,}")


_HEDGED_FINDING_PATTERNS = [
    re.compile(r"\bthe study (?:aim(?:s|ed)?|sought|intended|planned|proposed|set out|seeks?) to\b", re.IGNORECASE),
    re.compile(r"\bthe project (?:aim(?:s|ed)?|sought|intended|planned|proposed|set out|seeks?) to\b", re.IGNORECASE),
    re.compile(r"\bthe (?:report|document|paper|initiative|programme?|analysis) (?:aim(?:s|ed)?|sought|intended|planned|proposed|set out|seeks?) to\b", re.IGNORECASE),
    re.compile(r"\bobjectives? (?:was|were|is|are) to\b", re.IGNORECASE),
    re.compile(r"\bin order to (?:assess|evaluate|measure|determine|compare|examine|investigate)\b", re.IGNORECASE),
    re.compile(r"\bwill\s+(?:assess|evaluate|measure|determine|compare|examine)\b", re.IGNORECASE),
    re.compile(r"\bdoes not (?:provide|report|state|contain|include|offer|specify)\b", re.IGNORECASE),
    re.compile(r"\bdoes not yet (?:provide|report|have)\b", re.IGNORECASE),
    re.compile(r"\bno (?:data|evidence|quantitative|measurable|specific) (?:measures?|data|findings?|impact|outcomes?)\b", re.IGNORECASE),
    re.compile(r"\bbaseline (?:evaluation|report|survey)\b", re.IGNORECASE),
    re.compile(r"\bnot provide(?:d|s)? specific\b", re.IGNORECASE),
    re.compile(r"\bis a baseline\b", re.IGNORECASE),
    re.compile(r"\bis an? (?:design|protocol|proposal|plan|scope) document\b", re.IGNORECASE),
]


def _finding_is_hedged(text: str) -> bool:
    """Return True if a single key_finding string is meta-language about the
    study itself rather than an outcome — e.g. 'the study aims to evaluate'
    or 'the document does not provide specific quantitative measures'."""
    if not isinstance(text, str) or not text.strip():
        return True
    return any(p.search(text) for p in _HEDGED_FINDING_PATTERNS)


def _source_has_real_evidence(
    key_findings: list[str],
    evidence: str,
    effect_size: str = "",
    mechanism: str = "",
) -> bool:
    """A mapped source is kept only if at least ONE of its key_findings is
    non-hedged, OR its `effect_size` is non-empty, OR its `evidence` paragraph
    contains a concrete number. Pure meta-descriptions ('the study aims to…',
    'the document does not provide specific measures…') fail this check and
    the source is dropped in the map stage, before it can pollute the
    synthesis or get cited with fabricated numbers.
    """
    if (effect_size or "").strip():
        return True

    non_hedged = [k for k in (key_findings or []) if not _finding_is_hedged(k)]
    if non_hedged:
        return True

    evidence_text = (evidence or "").strip()
    if evidence_text and not _finding_is_hedged(evidence_text):
        has_number = bool(re.search(r"\d{2,}|\d+\s*%|\$\d", evidence_text))
        if has_number:
            return True

    mech = (mechanism or "").strip()
    if mech and not _finding_is_hedged(mech) and len(mech.split()) >= 10:
        return True

    return False


_LEAD_LABEL_RE = re.compile(
    r"""^\s*
        (?:\#{1,6}\s*)?                         # optional markdown heading hashes
        (?:[*_]{1,3})?                          # optional opening bold/italic
        \s*
        (?:opening|lead(?:\s+paragraph)?|
           introduction|intro|overview|
           summary|tl;?dr)
        \s*
        (?:[*_]{1,3})?                          # optional closing bold/italic
        \s*
        [:\-\u2014\u2013]                       # colon / dash / em-dash / en-dash
        (?:[*_]{1,3})?                          # optional trailing bold/italic
        \s*
    """,
    re.IGNORECASE | re.VERBOSE,
)

_LEAD_LABEL_BARE_LINE_RE = re.compile(
    r"""^\s*
        (?:\#{1,6}\s*)?
        (?:[*_]{1,3})?\s*
        (?:opening|lead(?:\s+paragraph)?|
           introduction|intro|overview|
           summary|tl;?dr)
        \s*(?:[*_]{1,3})?\s*
        $
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _strip_lead_label(answer: str) -> str:
    """Remove any `Opening:` / `**Opening:**` / `Lead:` / `Summary:` label that
    Nova sometimes prepends to the lead paragraph despite the prompt telling
    it not to.

    Only strips the label from the very first non-empty line; never touches
    later content. If the label is on its own line, also drops that line.
    """
    if not answer:
        return answer
    lines = answer.split("\n")
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        if _LEAD_LABEL_BARE_LINE_RE.match(ln):
            del lines[i]
            return "\n".join(lines).lstrip("\n")
        stripped = _LEAD_LABEL_RE.sub("", ln, count=1)
        if stripped == ln:
            return answer
        if not stripped.strip():
            del lines[i]
        else:
            lines[i] = stripped
        return "\n".join(lines)
    return answer


_EMPTY_SECTION_BODY_RE = re.compile(
    r"^\s*(\(\s*no\s+assigned\s+sources?\s*\)|no\s+assigned\s+sources?\.?|"
    r"n/a|none|not\s+applicable|no\s+sources?\s+available\.?)\s*$",
    re.IGNORECASE,
)


def _strip_empty_sections(answer: str) -> str:
    """Remove any `## Heading` section whose body (until the next `## ` or EOF)
    contains no `[N]` citation and/or matches a "no assigned sources" placeholder.

    This is a safety net in case the reducer still emits empty sections despite
    the plan telling it not to.
    """
    if not answer:
        return answer
    lines = answer.split("\n")
    sections: list[tuple[int, str]] = []
    for i, ln in enumerate(lines):
        if ln.startswith("## "):
            sections.append((i, ln))
    if not sections:
        return answer

    keep_mask = [True] * len(lines)
    for idx, (start, heading) in enumerate(sections):
        end = sections[idx + 1][0] if idx + 1 < len(sections) else len(lines)
        body_lines = lines[start + 1:end]
        body_text = "\n".join(body_lines).strip()
        has_citation = bool(_CITATION_RE.search(body_text))
        non_blank = [ln for ln in body_lines if ln.strip()]
        empty_placeholder = (
            len(non_blank) <= 1
            and all(_EMPTY_SECTION_BODY_RE.match(ln.strip()) or not ln.strip() for ln in body_lines)
        )
        heading_lower = heading.lower()
        is_bottom_line = "bottom line" in heading_lower
        if is_bottom_line:
            continue
        if not has_citation or empty_placeholder:
            for j in range(start, end):
                keep_mask[j] = False

    kept = [ln for ln, k in zip(lines, keep_mask) if k]
    result = "\n".join(kept)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result


def _trim_citation_bombs(answer: str, max_per_clump: int = 2) -> tuple[str, set[int]]:
    """Find any run of 3+ consecutive `[N]` tokens and trim to the first
    `max_per_clump`. Returns the trimmed answer and the set of source IDs
    that were displaced (so downstream enrich can re-insert them)."""
    displaced: set[int] = set()

    def _trim(match: re.Match) -> str:
        clump = match.group(0)
        ids = _CITATION_RE.findall(clump)
        kept = ids[:max_per_clump]
        removed = ids[max_per_clump:]
        for rid in removed:
            try:
                displaced.add(int(rid))
            except ValueError:
                pass
        return "".join(f"[{x}]" for x in kept)

    trimmed = _CITATION_CLUMP_RE.sub(_trim, answer)
    return trimmed, displaced


def diversify_chunks(chunks: list[dict], per_doc_cap: int = PER_DOC_CHUNK_CAP) -> list[dict]:
    """Sort by score, keep at most per_doc_cap chunks per unique document."""
    sorted_chunks = sorted(
        chunks,
        key=lambda c: -(c.get("score") or c.get("rrf_score") or 0.0),
    )
    by_doc: dict[str, list[dict]] = {}
    kept: list[dict] = []
    for c in sorted_chunks:
        key = c.get("s3_key") or (c.get("metadata") or {}).get("s3_key") or ""
        if not key:
            continue
        lst = by_doc.setdefault(key, [])
        if len(lst) < per_doc_cap:
            lst.append(c)
            kept.append(c)
    return kept


def group_chunks_by_doc(chunks: list[dict]) -> dict[str, dict]:
    """Group diversified chunks by s3_key. Returns {s3_key: {title, chunks}}."""
    grouped: dict[str, dict] = {}
    for c in chunks:
        key = c.get("s3_key") or (c.get("metadata") or {}).get("s3_key") or ""
        if not key:
            continue
        meta = c.get("metadata") or {}
        title = c.get("doc_title") or meta.get("title") or key.split("/")[-1]
        text = (
            c.get("chunk_text")
            or c.get("text_preview")
            or meta.get("chunk_text")
            or meta.get("summary")
            or meta.get("text")
            or ""
        )
        score = c.get("score") or c.get("rrf_score") or 0.0
        entry = grouped.setdefault(
            key,
            {"s3_key": key, "title": title, "chunks": [], "max_score": 0.0},
        )
        entry["chunks"].append(text)
        entry["max_score"] = max(entry["max_score"], float(score))
    return grouped


def rank_docs(grouped: dict[str, dict], limit: int) -> list[dict]:
    """Return doc entries sorted by max_score, capped at `limit`."""
    items = list(grouped.values())
    items.sort(key=lambda d: -d.get("max_score", 0.0))
    return items[:limit]


def prep_web_sources(web_results: list[dict], web_page_texts: dict[str, str], limit: int) -> list[dict]:
    """Prepare web sources, preferring ones with full-page analysis text."""
    seen: set[str] = set()
    with_text: list[dict] = []
    without_text: list[dict] = []
    for r in web_results:
        url = r.get("url", "")
        if not url or url in seen:
            continue
        seen.add(url)
        entry = {
            "url": url,
            "title": r.get("title", "") or url,
            "snippet": r.get("snippet", ""),
            "page_text": web_page_texts.get(url, ""),
        }
        if entry["page_text"]:
            with_text.append(entry)
        else:
            without_text.append(entry)

    for url, page_text in (web_page_texts or {}).items():
        if not url or url in seen or not page_text:
            continue
        seen.add(url)
        with_text.append({
            "url": url,
            "title": url,
            "snippet": "",
            "page_text": page_text,
        })

    return (with_text + without_text)[:limit]


def _emit_status(events: list[dict], message: str) -> None:
    events.append({"type": "status", "message": message})


DEFAULT_SUBQUESTION_ANGLES = [
    "Evidence and measured outcomes",
    "Implementation and scaling considerations",
    "Limitations, caveats, and open questions",
]


def decompose_query(
    query: str,
    outline_hints: list[str],
    events: list[dict],
) -> list[str]:
    """Decompose the query into 3-5 sub-questions; seeded by outline_hints.

    Guarantees AT LEAST 3 distinct sub-questions for research queries so the
    final answer has multiple `##` section headings instead of collapsing
    into one big bucket. If the LLM returns fewer than 3, we pad with
    thematic defaults (evidence, implementation, limitations).
    """

    def _pad_to_min(subs: list[str]) -> list[str]:
        cleaned = [s.strip() for s in subs if isinstance(s, str) and s.strip()]
        seen_norms: set[str] = set()
        unique: list[str] = []
        for s in cleaned:
            norm = re.sub(r"\s+", " ", s.strip().lower())
            if norm in seen_norms:
                continue
            seen_norms.add(norm)
            unique.append(s)
        for default in DEFAULT_SUBQUESTION_ANGLES:
            if len(unique) >= 3:
                break
            norm = default.lower()
            if norm in seen_norms:
                continue
            unique.append(default)
            seen_norms.add(norm)
        return unique[:5]

    if outline_hints and len(outline_hints) >= 3:
        cleaned = [h.strip() for h in outline_hints if h.strip()]
        if cleaned:
            _emit_status(events, f"Using {len(cleaned)} outline hints from agent")
            return _pad_to_min(cleaned)

    _emit_status(events, "Decomposing question into sub-questions...")

    prompt = f"""Decompose the following user question into 3 to 5 focused sub-questions that together cover the full scope. Each sub-question MUST address a DISTINCT thematic angle — do NOT restate the question or emit near-duplicate sub-questions.

User question: {query}

Good decomposition example for "What are the most effective interventions to reduce malnutrition in children under 5?":
1. Direct treatment interventions for acute and moderate malnutrition (CMAM, RUTF, therapeutic feeding)
2. Preventive nutrition strategies (complementary feeding, breastfeeding support, micronutrient supplementation)
3. Community-based and multisectoral approaches (BCC, income/agriculture programs, water and sanitation)
4. Implementation, coverage, and scaling considerations

Bad decomposition (what NOT to do): a single sub-question that reads like the user's question, or two sub-questions that restate the same theme.

You MUST return between 3 and 5 sub-questions. Do NOT return just 1 or 2.

{"Hints from prior analysis: " + "; ".join(outline_hints) if outline_hints else ""}

Return ONLY a JSON object: {{"sub_questions": ["...", "...", ...]}}"""

    try:
        raw = call_nova_pro(prompt, max_tokens=DECOMPOSE_MAX_TOKENS, temperature=0.3)
        parsed = parse_json_response(raw)
        if isinstance(parsed, dict):
            sqs = parsed.get("sub_questions", [])
            padded = _pad_to_min(sqs)
            if padded:
                if len(sqs) < 3:
                    sys.stderr.write(
                        f"[synth.decompose] LLM returned {len(sqs)} sub-questions; "
                        f"padded to {len(padded)} with defaults\n"
                    )
                    sys.stderr.flush()
                return padded
    except Exception as e:
        sys.stderr.write(f"[synth.decompose] failed: {e}\n")
        sys.stderr.flush()

    seed = outline_hints if outline_hints else [query]
    return _pad_to_min(seed)


def _map_kb_doc(
    idx: int,
    doc: dict,
    sub_questions: list[str],
    query: str,
    deep_read_texts: dict[str, str],
) -> dict | None:
    """Run one Nova call summarizing a single KB document. Returns mapped source dict or None."""
    s3_key = doc["s3_key"]
    title = doc.get("title", s3_key)
    is_upload = bool(doc.get("is_upload"))

    deep_text = deep_read_texts.get(s3_key, "")
    if deep_text:
        body = deep_text[:MAP_DEEP_TEXT_LIMIT]
        body_label = "Upload analysis" if is_upload else "Deep-read analysis"
    else:
        chunks_joined = "\n\n---\n\n".join(doc.get("chunks", []))
        body = chunks_joined[:MAP_CHUNK_TEXT_LIMIT]
        body_label = "Retrieved chunks"

    if not body.strip():
        return None

    sub_q_list = "\n".join(f"  {i + 1}. {q}" for i, q in enumerate(sub_questions))

    if is_upload:
        # Uploaded files are the primary source by definition when the
        # user asked about them. Skip the "is this document relevant to a
        # research question" gate — the user-attached file IS the topic.
        # Ask for a structured, citable summary of the file itself.
        prompt = f"""You are summarizing the USER'S UPLOADED DOCUMENT. The user has
asked: {query}

The user attached this file and wants an explanation of it. The file IS
the topic — treat relevance as high (8-9) and on_topic as true.

Sub-questions the synthesis will address:
{sub_q_list}

Document title: {title}
Document source: uploaded by the user

{body_label}:
{body}

Return ONLY a JSON object with this shape:
{{
  "on_topic": true,
  "relevance": 9,
  "key_findings": ["specific claim/fact from the document", ...],
  "evidence": "one-paragraph factual summary of what the document actually says — the topic, structure, main arguments, specific examples/numbers",
  "mechanism": "if the document describes how something works (a process, algorithm, framework), the causal chain in 1-2 sentences. Empty string if not applicable.",
  "effect_size": "the most quotable specific detail from the document — a number, a defined term, a named example. Empty string if the document is purely conceptual.",
  "population_setting": "what the document covers: subject domain, scope (e.g. 'Lecture notes on attention mechanisms in transformer models, CS581 graduate-level course')",
  "caveats": "explicit limitations the document itself notes, or empty string",
  "relevant_sub_questions": [1, 2, 3],
  "quote": "the single most quotable sentence verbatim from the document"
}}

CRITICAL rules for upload summarization:
- DO NOT fabricate numbers, named entities, or claims. If the document doesn't state it, leave the field empty.
- DO NOT hedge with phrases like "the document discusses X in a general way" — name the specific X.
- Pull REAL specifics: defined terms, equations by name, specific examples the author used, chapter/section titles if numbered.
- If the document is a lecture/textbook, key_findings should be CONCEPTS or CLAIMS the lecture teaches, not meta-statements about the lecture."""
    else:
        prompt = f"""You are summarizing ONE document for a research synthesis.

User question: {query}

Sub-questions the synthesis will address:
{sub_q_list}

Document title: {title}
Document s3_key: {s3_key}

{body_label}:
{body}

First, judge whether this document actually helps answer the user question.
Return ONLY a JSON object with this shape:
{{
  "on_topic": true|false,
  "relevance": 0-10,
  "key_findings": ["specific finding with numbers/outcomes", ...],
  "evidence": "one-paragraph summary with stats, country names, program names, dates",
  "mechanism": "HOW the intervention/effect works — the causal chain in 1-2 sentences (e.g. 'Task-shifts severe-acute-malnutrition treatment from hospitals to community health workers using ready-to-use therapeutic food (RUTF), which keeps mild cases out of inpatient wards and catches cases earlier.')",
  "effect_size": "the most quotable magnitude or comparison from the source (e.g. '96.8% recovery rate vs. baseline 62%', 'reduced stunting by 4% over 18 months', '30-40% recovery for SAM'). If no quantitative measure, extract the strongest qualitative comparative claim. Empty string if genuinely none.",
  "population_setting": "who and where: target population, country/region, scale, timeframe (e.g. 'children 0-5 in Ancash and Huancavelica, Peru, 2007-2011, ~15,000 children').",
  "caveats": "limitations the source itself acknowledges: small sample, short follow-up, context-dependence, conflicting results (1 sentence, or empty string).",
  "relevant_sub_questions": [1, 3],
  "quote": "the single most quotable sentence or fact (verbatim if possible)"
}}

Relevance rubric (be strict — avoid false positives):
- 0-2: Off-topic. The document is about a different subject, even if it shares keywords. Example: the user asked about Apple stock drivers and the document is about "tips to grow a small business" — that is 0.
- 3-4: Tangentially related (mentions the topic in passing, or only shares one shared keyword). Still NOT useful enough to cite in the final answer.
- 5-6: On-topic but general / background. Provides context but limited direct evidence.
- 7-8: Directly relevant with specific data or analysis for at least one sub-question.
- 9-10: Highly relevant — contains the specific numbers, cases, or arguments needed.

CRITICAL: set `on_topic=false` whenever relevance is 4 or below. An on_topic=false source will be DISCARDED and must not appear in the synthesis. When on_topic=false, set all other fields to empty strings / empty lists.

EVIDENCE-ONLY RULE: Only extract a key_finding that states a concrete RESULT, outcome, or claim. DO NOT extract meta-language about the study itself — phrases like "the study aims to evaluate…", "the project plans to measure…", "the document does not provide specific quantitative measures…", or "this is a baseline evaluation, so it does not yet have outcome data" are NOT key findings. If the document is a proposal, baseline survey, or scoping report with no outcome data, set relevance ≤ 4 and on_topic=false — it cannot serve as evidence in an interventions answer. Meta-observations about missing data are a dead giveaway that the source should be dropped.

Be specific and data-driven. Do NOT fabricate numbers, mechanisms, or caveats — if the document does not state them, return an empty string for that field. Do NOT strain to find "key findings" in a document that is not actually about the user's topic — return on_topic=false instead."""

    try:
        raw = call_nova_pro(prompt, max_tokens=MAP_MAX_TOKENS, temperature=0.2)
        parsed = parse_json_response(raw)
        if not isinstance(parsed, dict):
            return None
        on_topic = parsed.get("on_topic")
        if isinstance(on_topic, str):
            on_topic = on_topic.strip().lower() in ("true", "yes", "1")
        try:
            relevance = int(parsed.get("relevance", 0))
        except (TypeError, ValueError):
            relevance = 0
        if on_topic is False or (on_topic is None and relevance <= 4):
            sys.stderr.write(
                f"[synth.map_kb] dropped off-topic {s3_key[:60]} "
                f"(on_topic={on_topic}, relevance={relevance})\n"
            )
            return None
        key_findings = parsed.get("key_findings") or []
        if not isinstance(key_findings, list):
            key_findings = []
        key_findings = [k for k in key_findings if isinstance(k, str) and k.strip()]
        if not key_findings and not parsed.get("evidence"):
            return None
        evidence_str = parsed.get("evidence", "") or ""
        effect_size_str = (parsed.get("effect_size") or "").strip()
        mechanism_str = (parsed.get("mechanism") or "").strip()
        # The "real evidence" rubric is intervention-research-specific —
        # it drops sources that lack outcome numbers. That's correct for
        # KB/web sources (which must justify their citation in an
        # evidence-based answer) but WRONG for user uploads: an
        # appointment PDF, resume, lecture notes, or recipe won't have
        # "effect sizes", yet the user explicitly wants us to explain it.
        # For uploads we keep the mapped source as long as it has any
        # non-empty key_findings or evidence paragraph.
        if not is_upload:
            if not _source_has_real_evidence(
                key_findings, evidence_str, effect_size_str, mechanism_str
            ):
                sys.stderr.write(
                    f"[synth.map_kb] dropped hedged/no-data source {s3_key[:60]} "
                    f"(relevance={relevance}, all findings hedged)\n"
                )
                return None
            non_hedged_findings = [k for k in key_findings if not _finding_is_hedged(k)]
        else:
            # For uploads, keep all findings verbatim — hedging filters
            # are tuned for study-meta-language that doesn't apply here.
            non_hedged_findings = key_findings
        return {
            "source_id": idx,
            "type": "upload" if is_upload else "kb",
            "s3_key": s3_key,
            "title": title,
            "relevance": relevance,
            "key_findings": non_hedged_findings or key_findings,
            "evidence": evidence_str,
            "mechanism": mechanism_str,
            "effect_size": effect_size_str,
            "population_setting": (parsed.get("population_setting") or "").strip(),
            "caveats": (parsed.get("caveats") or "").strip(),
            "relevant_sub_questions": [
                i for i in (parsed.get("relevant_sub_questions") or [])
                if isinstance(i, int)
            ],
            "quote": parsed.get("quote", "") or "",
        }
    except Exception as e:
        sys.stderr.write(f"[synth.map_kb] failed for {s3_key}: {e}\n")
        return None


def _map_web_source(
    idx: int,
    web: dict,
    sub_questions: list[str],
    query: str,
) -> dict | None:
    """Run one Nova call summarizing a single web source."""
    url = web["url"]
    title = web.get("title", url)

    page_text = web.get("page_text", "")
    if page_text:
        body = page_text[:MAP_DEEP_TEXT_LIMIT]
        body_label = "Full-page analysis"
    else:
        body = web.get("snippet", "")
        body_label = "Search snippet"

    if not body.strip():
        return None

    sub_q_list = "\n".join(f"  {i + 1}. {q}" for i, q in enumerate(sub_questions))

    prompt = f"""You are summarizing ONE web source for a research synthesis.

User question: {query}

Sub-questions the synthesis will address:
{sub_q_list}

Web source title: {title}
URL: {url}

{body_label}:
{body}

First, judge whether this source actually helps answer the user question.
Return ONLY a JSON object:
{{
  "on_topic": true|false,
  "relevance": 0-10,
  "key_findings": ["specific finding with numbers/outcomes", ...],
  "evidence": "one-paragraph summary with stats and named programs",
  "mechanism": "HOW the finding/effect works — the causal chain in 1-2 sentences (empty string if the source is purely descriptive).",
  "effect_size": "the strongest magnitude or comparative number from the source (e.g. '149 million stunted globally', '30-40% recovery SAM', 'reduced mortality by 45%'). Empty string if none.",
  "population_setting": "who, where, when, scale (empty string if not specified).",
  "caveats": "limitations the source itself calls out (1 sentence or empty string).",
  "relevant_sub_questions": [1, 2],
  "quote": "the best quotable sentence"
}}

Relevance rubric (be strict):
- 0-2: Off-topic. Shares incidental keywords but covers a different subject (e.g. the user asked about Apple stock drivers and this page is about "tips to grow a small business" — that is 0).
- 3-4: Tangentially related, not useful as a citation.
- 5-6: On-topic background/context.
- 7-8: Directly relevant with specific data for at least one sub-question.
- 9-10: Highly relevant — contains the exact numbers, cases, or analysis needed.

CRITICAL: set `on_topic=false` whenever relevance is 4 or below. An on_topic=false source will be DISCARDED and must not appear in the synthesis. When on_topic=false, set all other fields to empty strings / empty lists.

EVIDENCE-ONLY RULE: Only extract a key_finding that states a concrete RESULT, outcome, or claim. DO NOT extract meta-language — phrases like "the study aims to evaluate…", "the page does not provide specific quantitative measures…", or "this is a protocol/proposal" are NOT key findings. If the page has no outcome data (it's an announcement, protocol, or landing page), set relevance ≤ 4 and on_topic=false. Meta-observations about missing data are a dead giveaway that the source should be dropped.

Be specific. Do NOT fabricate numbers, mechanisms, or caveats — if the page doesn't state them, return an empty string for that field. Do NOT strain to invent key findings from a page that is not actually about the user's topic — return on_topic=false."""

    try:
        raw = call_nova_pro(prompt, max_tokens=MAP_MAX_TOKENS, temperature=0.2)
        parsed = parse_json_response(raw)
        if not isinstance(parsed, dict):
            return None
        on_topic = parsed.get("on_topic")
        if isinstance(on_topic, str):
            on_topic = on_topic.strip().lower() in ("true", "yes", "1")
        try:
            relevance = int(parsed.get("relevance", 0))
        except (TypeError, ValueError):
            relevance = 0
        if on_topic is False or (on_topic is None and relevance <= 4):
            sys.stderr.write(
                f"[synth.map_web] dropped off-topic {url[:80]} "
                f"(on_topic={on_topic}, relevance={relevance})\n"
            )
            return None
        key_findings = parsed.get("key_findings") or []
        if not isinstance(key_findings, list):
            key_findings = []
        key_findings = [k for k in key_findings if isinstance(k, str) and k.strip()]
        if not key_findings and not parsed.get("evidence"):
            return None
        evidence_str = parsed.get("evidence", "") or ""
        effect_size_str = (parsed.get("effect_size") or "").strip()
        mechanism_str = (parsed.get("mechanism") or "").strip()
        if not _source_has_real_evidence(
            key_findings, evidence_str, effect_size_str, mechanism_str
        ):
            sys.stderr.write(
                f"[synth.map_web] dropped hedged/no-data source {url[:80]} "
                f"(relevance={relevance}, all findings hedged)\n"
            )
            return None
        non_hedged_findings = [k for k in key_findings if not _finding_is_hedged(k)]
        return {
            "source_id": idx,
            "type": "web",
            "url": url,
            "title": title,
            "relevance": relevance,
            "key_findings": non_hedged_findings or key_findings,
            "evidence": evidence_str,
            "mechanism": mechanism_str,
            "effect_size": effect_size_str,
            "population_setting": (parsed.get("population_setting") or "").strip(),
            "caveats": (parsed.get("caveats") or "").strip(),
            "relevant_sub_questions": [
                i for i in (parsed.get("relevant_sub_questions") or [])
                if isinstance(i, int)
            ],
            "quote": parsed.get("quote", "") or "",
        }
    except Exception as e:
        sys.stderr.write(f"[synth.map_web] failed for {url}: {e}\n")
        return None


def run_map_stage(
    kb_docs: list[dict],
    web_sources: list[dict],
    sub_questions: list[str],
    query: str,
    deep_read_texts: dict[str, str],
    events: list[dict],
) -> list[dict]:
    """Run parallel per-source Nova calls. Returns list of mapped source dicts."""
    _emit_status(
        events,
        f"Analyzing {len(kb_docs)} documents and {len(web_sources)} web sources in parallel...",
    )

    tasks: list = []
    idx = 1
    for d in kb_docs:
        tasks.append(("kb", idx, d))
        idx += 1
    for w in web_sources:
        tasks.append(("web", idx, w))
        idx += 1

    mapped: list[dict] = []
    with ThreadPoolExecutor(max_workers=MAP_WORKERS) as pool:
        futures = {}
        for kind, i, payload in tasks:
            if kind == "kb":
                fut = pool.submit(_map_kb_doc, i, payload, sub_questions, query, deep_read_texts)
            else:
                fut = pool.submit(_map_web_source, i, payload, sub_questions, query)
            futures[fut] = (kind, i, payload)

        for fut in as_completed(futures):
            try:
                result = fut.result(timeout=60)
            except Exception as e:
                sys.stderr.write(f"[synth.map] task failed: {e}\n")
                result = None
            if result:
                mapped.append(result)

    mapped.sort(key=lambda m: m["source_id"])
    return mapped


CROSS_CUTTING_TITLE = "Additional cross-cutting evidence"


CROSS_CUTTING_MIN_RELEVANCE = 6


def _assign_sources_to_sections(
    sub_questions: list[str],
    mapped: list[dict],
) -> tuple[list[list[int]], list[int]]:
    """For each sub-question index i, return the list of source IDs that should
    be cited in that section, plus a separate list of unassigned source IDs
    that belong in a cross-cutting catch-all section.

    A source is assigned ONLY to sections its map-stage tagged as relevant
    (via `relevant_sub_questions`). Sources with no matching tag and a
    relevance score >= CROSS_CUTTING_MIN_RELEVANCE are returned as unassigned
    (cross-cutting catch-all). Sources with no tag AND low relevance are
    dropped entirely — they would otherwise pollute the answer.

    Rebalance step: if ≥70% of sources land in a single bucket and other
    buckets are empty, we redistribute the overflow to the empty buckets so
    the final answer gets ≥3 thematic `##` sections instead of one flat list.
    """
    n_sections = len(sub_questions)
    if n_sections == 0:
        high_rel = [
            m["source_id"]
            for m in mapped
            if int(m.get("relevance") or 0) >= CROSS_CUTTING_MIN_RELEVANCE
        ]
        return [], high_rel

    buckets: list[list[int]] = [[] for _ in range(n_sections)]
    assigned: set[int] = set()

    for m in mapped:
        sid = m["source_id"]
        tags = [t for t in (m.get("relevant_sub_questions") or []) if isinstance(t, int)]
        valid_tags = [t - 1 for t in tags if 1 <= t <= n_sections]
        if valid_tags:
            primary = valid_tags[0]
            buckets[primary].append(sid)
            assigned.add(sid)

    unassigned: list[int] = []
    for m in mapped:
        sid = m["source_id"]
        if sid in assigned:
            continue
        relevance = int(m.get("relevance") or 0)
        if relevance >= CROSS_CUTTING_MIN_RELEVANCE:
            unassigned.append(sid)
        else:
            sys.stderr.write(
                f"[synth.reduce] dropped unassigned low-relevance source "
                f"id={sid} relevance={relevance} title="
                f"{(m.get('title') or '')[:80]!r}\n"
            )

    total_assigned = sum(len(b) for b in buckets)
    if n_sections >= 3 and total_assigned >= 6:
        sorted_bucket_indices = sorted(
            range(n_sections), key=lambda i: -len(buckets[i])
        )
        largest = sorted_bucket_indices[0]
        largest_count = len(buckets[largest])
        if largest_count / total_assigned >= 0.70:
            empty_indices = [i for i in range(n_sections) if not buckets[i]]
            if empty_indices:
                rel_lookup = {m["source_id"]: int(m.get("relevance") or 0) for m in mapped}
                keep_in_largest = max(
                    3, (total_assigned + n_sections - 1) // n_sections
                )
                overflow = buckets[largest][keep_in_largest:]
                buckets[largest] = buckets[largest][:keep_in_largest]
                overflow.sort(key=lambda sid: -rel_lookup.get(sid, 0))
                for sid in overflow:
                    if not empty_indices:
                        empty_indices = [
                            i for i in range(n_sections)
                            if i != largest and len(buckets[i]) < keep_in_largest
                        ]
                        if not empty_indices:
                            buckets[largest].append(sid)
                            continue
                    target = min(empty_indices, key=lambda i: len(buckets[i]))
                    buckets[target].append(sid)
                    if len(buckets[target]) >= keep_in_largest:
                        empty_indices = [i for i in empty_indices if i != target]
                sys.stderr.write(
                    f"[synth.reduce] rebalanced dominant bucket "
                    f"{largest} ({largest_count} -> {len(buckets[largest])}) "
                    f"across {n_sections} sections for thematic diversity\n"
                )
                sys.stderr.flush()

    return buckets, unassigned


def _format_critic_feedback(issues: list[dict]) -> str:
    """Render critic issues as a block for prepending to synthesis prompts.

    Critical issues (unsupported_claim, shallow_bullet) are surfaced first
    and with extra emphasis because those are the ones the reducer tends to
    half-heartedly address on rewrite. Each issue type also gets a tailored
    directive so Nova knows HOW to fix it rather than just WHAT is wrong.
    """
    if not issues:
        return ""

    priority_order = {
        "unsupported_claim": 0,
        "shallow_bullet": 1,
        "deflection": 2,
        "missing_number": 3,
        "gap": 4,
        "wrong_classification": 5,
    }
    sorted_issues = sorted(
        issues, key=lambda i: priority_order.get(i.get("type", ""), 99)
    )

    lines = [
        "## CRITIC FEEDBACK — THIS IS A REFINEMENT PASS",
        "",
        "The previous draft of this answer was reviewed and FAILED. You are "
        "regenerating it. The issues below MUST be fixed in this revision — "
        "each one is a critical failure, not a style nit.",
        "",
        "Issues to fix:",
    ]
    for i, issue in enumerate(sorted_issues, start=1):
        itype = issue.get("type", "")
        desc = issue.get("description", "")
        action = issue.get("suggested_action", "")
        lines.append(f"  {i}. [{itype.upper()}] {desc}")
        if action:
            lines.append(f"     -> Required fix: {action}")

    lines.append("")
    lines.append("Type-specific directives for this revision:")
    types_present = {i.get("type", "") for i in issues}
    if "unsupported_claim" in types_present:
        lines.append(
            "  - UNSUPPORTED_CLAIM: A specific number or finding was "
            "attributed to a source that does not contain it (usually a "
            "headline statistic copy-pasted across multiple sources). In "
            "this rewrite, each bullet's numbers and facts MUST come from "
            "the mapped fields of the source it cites — NEVER from another "
            "source's fields. If source [X] does not have the number, that "
            "number cannot appear in [X]'s bullet."
        )
    if "shallow_bullet" in types_present:
        lines.append(
            "  - SHALLOW_BULLET: Too many previous bullets were under 45 "
            "words and read as labels. In this rewrite, every body bullet "
            "MUST be 50-90 words and include: (a) what the intervention is, "
            "(b) how it works (mechanism), (c) a concrete number/setting, "
            "(d) a caveat when noted. Count your words per bullet before "
            "finishing. It is better to emit FEWER bullets at correct depth "
            "than more bullets at shallow depth."
        )
    if "deflection" in types_present:
        lines.append(
            "  - DEFLECTION: The previous draft told the user to visit "
            "another site. In this rewrite, extract the concrete value "
            "from the mapped source material and REPORT it directly."
        )
    if "missing_number" in types_present:
        lines.append(
            "  - MISSING_NUMBER: The previous draft lacked concrete data. "
            "The first sentence MUST contain a specific number, value, "
            "date, or quantity from the sources."
        )

    return "\n".join(lines) + "\n\n"


def run_reduce_stage(
    query: str,
    sub_questions: list[str],
    mapped: list[dict],
    events: list[dict],
    critic_feedback: str = "",
) -> str:
    """Produce the final answer from mapped source summaries."""
    _emit_status(
        events,
        f"Synthesizing final answer from {len(mapped)} sources...",
    )

    source_blocks: list[str] = []
    for m in mapped:
        findings = "\n".join(f"    - {f}" for f in m.get("key_findings", []))
        mechanism = (m.get("mechanism") or "").strip()
        effect_size = (m.get("effect_size") or "").strip()
        population = (m.get("population_setting") or "").strip()
        caveats = (m.get("caveats") or "").strip()
        block = (
            f"[{m['source_id']}] {m.get('title', '')}\n"
            f"  Type: {m.get('type', 'kb')}\n"
            f"  Key findings:\n{findings or '    (none)'}\n"
            f"  Evidence: {m.get('evidence', '')}\n"
            f"  Mechanism (how it works): {mechanism or '(not stated)'}\n"
            f"  Effect size / magnitude: {effect_size or '(not quantified)'}\n"
            f"  Population / setting: {population or '(not specified)'}\n"
            f"  Caveats / limitations: {caveats or '(none noted)'}\n"
            f"  Quote: {m.get('quote', '')}"
        )
        source_blocks.append(block)
    sources_text = "\n\n".join(source_blocks)

    section_assignments, unassigned = _assign_sources_to_sections(sub_questions, mapped)

    plan_entries: list[tuple[str, list[int]]] = []
    skipped_subquestions: list[str] = []
    for i, q in enumerate(sub_questions):
        ids = sorted(set(section_assignments[i]))
        if not ids:
            skipped_subquestions.append(q)
            continue
        plan_entries.append((q, ids))
    if unassigned:
        plan_entries.append((CROSS_CUTTING_TITLE, sorted(set(unassigned))))

    if not plan_entries:
        plan_entries.append(
            ("Key findings", sorted({m["source_id"] for m in mapped}))
        )

    section_blocks: list[str] = []
    for i, (heading, ids) in enumerate(plan_entries):
        ids_str = ", ".join(f"[{sid}]" for sid in ids)
        section_blocks.append(
            f"Section {i + 1}  (heading line: `## {heading}`)\n"
            f"  Primary sources for this section (must each be cited here, nowhere else): {ids_str}\n"
            f"  Write 2-4 bullets per PRIMARY source in this section — do NOT re-cite these IDs in other sections."
        )
    sections_text = "\n\n".join(section_blocks)

    skipped_note = ""
    if skipped_subquestions:
        bullets = "\n".join(f"  - {q}" for q in skipped_subquestions)
        skipped_note = (
            "\n\n## Sub-questions with NO relevant retrieved sources (do NOT "
            "include these as sections; do NOT fabricate content for them):\n"
            f"{bullets}"
        )

    num_sources = len(mapped)
    opening_id = mapped[0]["source_id"] if mapped else 1

    prompt = f"""{critic_feedback}You are writing a comprehensive, evidence-rich research synthesis.

User question: {query}

You have {num_sources} pre-summarized sources, each with a bracketed ID:

{sources_text}

## Section plan (follow exactly)

Each source has been assigned a SINGLE primary section below. Cite each source ID ONLY in its assigned section — never repeat citations across sections. This keeps the answer focused, non-repetitive, and easy to read.

{sections_text}{skipped_note}

## Output format (mandatory)

1. **Lead paragraph (3 sentences max).** Begin the answer DIRECTLY with a 2-3 sentence prose paragraph that frames the issue and contains one concrete statistic and exactly one inline citation (e.g., `[{opening_id}]`). Do NOT prefix this paragraph with any label such as `Opening:`, `Lead:`, `Introduction:`, `Summary:`, or a bold header — start the very first character of the answer with the first word of the sentence itself. This lead paragraph is the ONLY prose paragraph allowed anywhere.
2. **Section headings.** Each section heading line MUST start with `## ` (two hash marks + space) followed by the EXACT heading text given in the plan. Example: `## Management strategies including RUTF and CMAM`.
3. **Only the sections listed in the plan.** Do NOT invent extra section headings and do NOT include any heading from the "Sub-questions with NO relevant retrieved sources" list. Never write a heading followed by "(no assigned sources)", "No assigned sources", or an empty body — that is a critical failure. If the plan has only one section, write only that one section.
4. **Bullets only inside sections.** Every line inside a section after the heading MUST start with `- `. No paragraphs. No bold sub-headings. No sub-bullets.
5. **One source per bullet.** Default: one `[N]` per bullet. You may combine 2 citations as `[A][B]` only when the two sources state the same fact. NEVER more than 2 citations on a single bullet.
6. **Absolute citation-bomb prohibition.** You must never emit three or more `[N]` tokens in a row (e.g., `[4][5][11]` is FORBIDDEN — even in the opening, even in the Bottom line, even when summarizing). If you feel a claim is supported by many sources, pick the 1-2 strongest and leave the rest for their own bullets.
7. **No duplicate citations across sections.** Each source ID appears in exactly ONE section (the one it's listed under in the plan).
7a. **Consolidate identical facts (dedupe rule).** If multiple source blocks above contain near-identical findings (e.g., the same percentage, the same Peru-EPI-55% anecdote, the same mechanism description), emit ONE bullet about that shared fact with up to 2 citations `[A][B]`, not one bullet per source. Use the remaining sources' bullets for their UNIQUE contributions (different population, different mechanism, different caveat). Shipping three nearly-identical bullets with different single citations is a critical failure — it looks like citation-padding.
7b. **Anti-projection rule (hallucination prevention).** NEVER attach a specific numeric finding (e.g. "28% lower risk of X", "$6.61 per DALY", "96.8% recovery") to a source whose mapped fields do not contain that exact number. If only source [21]'s Effect size / key_findings mention "28%", then ONLY [21] gets that number in its bullet — even if the topic is shared, sources [2] and [22] must describe what THEIR data shows, not borrow [21]'s headline. Copy-pasting a headline statistic across multiple different sources' bullets is a critical factual failure.
8. **Deep, data-rich bullets (HARD REQUIREMENT — this is the #1 quality gate).** Write 2-3 bullets per primary source (NOT 1, NOT 4). **Each bullet must be 50-90 words** and must pack FOUR things:
   - (a) **What**: the specific intervention, finding, or claim,
   - (b) **How (mechanism)**: the causal chain from the source's `Mechanism` field (paraphrase in your own words — do NOT skip this even when the Mechanism field says "(not stated)"; in that case write a plausible one-clause mechanism inferred from `Evidence` / `key_findings`, otherwise omit the mechanism-clause rather than fabricate),
   - (c) **Magnitude / setting**: a concrete number, comparison, or range from `Effect size` and/or `Population / setting` (recovery rate, percentage, country, timeframe, sample size),
   - (d) **Caveat or condition** when the source calls one out (short clause from `Caveats`; omit if `(none noted)`).

   A one-line descriptive bullet such as *"Supplementary feeding programs are effective in reducing malnutrition [X]"* is a **critical failure** — it names a source without explaining it. Rewrite such bullets to include mechanism + magnitude + context from the source's structured fields.

   Example of the required depth (illustrative only, your bullets must come from the actual sources):
   *"- Community-based Management of Acute Malnutrition (CMAM) task-shifts severe-acute-malnutrition treatment from inpatient wards to community health workers using ready-to-use therapeutic food, which catches cases earlier and keeps mild cases out of hospital; a systematic review of CMAM programmes across 11 African and South-Asian countries reports ≥75% recovery for moderate acute malnutrition and &lt;10% mortality for severe acute malnutrition, though evidence on long-term stunting impact remains thin [23]."*
9. **Coverage.** Every source ID listed in the plan must appear at least once in the answer (in its assigned section). Missing a source is a critical failure.
10. **Bottom line.** End with a `## Bottom line` heading followed by 3-4 bullets. Each bullet cites AT MOST 2 sources. The Bottom line is a synthesis, not a citation roll-call — pick the single most representative source per claim.
11. **No sources/references appendix** — the UI renders source badges separately.
12. **Honesty.** Never invent facts. If a source's data does not support a claim you want to make, use a different finding from that source instead.

Write the final answer now."""

    system_prompt = (
        "You are an expert research synthesizer. You must cite every required "
        "source ID in its assigned section. Missing a required citation is a "
        "critical failure."
    )
    try:
        answer = call_nova_pro(
            prompt,
            system_prompt=system_prompt,
            max_tokens=REDUCE_MAX_TOKENS,
            temperature=0.2,
        )
        return answer.strip()
    except Exception as e:
        sys.stderr.write(
            f"[synth.reduce] primary call failed ({type(e).__name__}): {e}\n"
        )
        sys.stderr.flush()

    try:
        answer = call_nova_pro(
            prompt,
            system_prompt=system_prompt,
            max_tokens=REDUCE_FALLBACK_MAX_TOKENS,
            temperature=0.2,
        )
        sys.stderr.write(
            f"[synth.reduce] fallback call succeeded with "
            f"max_tokens={REDUCE_FALLBACK_MAX_TOKENS}\n"
        )
        sys.stderr.flush()
        return answer.strip()
    except Exception as e:
        sys.stderr.write(
            f"[synth.reduce] fallback call also failed ({type(e).__name__}): {e}\n"
        )
        sys.stderr.flush()
        return ""


def _cited_ids_in(answer: str) -> set[int]:
    return {int(m) for m in _CITATION_RE.findall(answer)}


_BULLET_LINE_LITERAL_RE = re.compile(r"^\s*[-*]\s+(.+)$")


def _extract_bullets(answer: str) -> set[str]:
    """Return the set of bullet bodies (text after `- `) in the answer.

    Used to diff before/after enrichment so we can validate ONLY the
    bullets enrich added. Bullets are normalized (whitespace collapsed)
    so trivial reformatting doesn't register as "new". Identical
    bullets in different sections collapse — that's fine because the
    enrichment guard only needs to reason about whether a bullet's
    body text is new vs. preexisting.
    """
    bullets: set[str] = set()
    for line in answer.split("\n"):
        m = _BULLET_LINE_LITERAL_RE.match(line)
        if not m:
            continue
        body = re.sub(r"\s+", " ", m.group(1).strip())
        if body:
            bullets.add(body)
    return bullets


def _validate_enriched_bullets(
    original: str,
    patched: str,
    valid_mapped_ids: set[int],
) -> tuple[str, int]:
    """Drop any bullet that enrich INSERTED whose citations contain an
    ID not in ``valid_mapped_ids``. Existing bullets are never touched.

    Returns ``(new_patched, dropped_count)``. The drop is conservative:
    if at least one citation on the new bullet IS a valid mapped ID,
    we keep the bullet but strip the bad ones; if all citations are
    invalid, we drop the entire bullet line (it would be an
    orphan-prose bullet otherwise).
    """
    if not patched or original == patched:
        return patched, 0

    original_bullets = _extract_bullets(original)
    dropped = 0

    out_lines: list[str] = []
    for line in patched.split("\n"):
        m = _BULLET_LINE_LITERAL_RE.match(line)
        if not m:
            out_lines.append(line)
            continue
        body = re.sub(r"\s+", " ", m.group(1).strip())
        if body in original_bullets:
            out_lines.append(line)
            continue

        cits = [int(x) for x in _CITATION_RE.findall(body)]
        if not cits:
            out_lines.append(line)
            continue
        bad = {c for c in cits if c not in valid_mapped_ids}
        if not bad:
            out_lines.append(line)
            continue
        good = [c for c in cits if c in valid_mapped_ids]
        if not good:
            dropped += 1
            sys.stderr.write(
                f"[synth.enrich] dropped enrich-inserted bullet with "
                f"all-invalid citations {sorted(bad)}: "
                f"{body[:120]!r}\n"
            )
            sys.stderr.flush()
            continue
        new_body = line
        for c in bad:
            new_body = new_body.replace(f"[{c}]", "")
        new_body = re.sub(r"\s+([.,;:])", r"\1", new_body)
        new_body = re.sub(r"[ \t]{2,}", " ", new_body)
        out_lines.append(new_body)

    if dropped:
        cleaned = "\n".join(out_lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned, dropped
    return "\n".join(out_lines), dropped


def run_enrich_stage(
    answer: str,
    mapped: list[dict],
    events: list[dict],
) -> str:
    """If any mapped sources are uncited, ask Nova to add evidence bullets that
    cite them. Unlike the previous pass, this is allowed to ADD short bullets
    to existing sections (it cannot remove text or change existing citations).

    Hardening: any bullet enrich INSERTS whose ``[N]`` token references a
    source NOT in ``mapped`` is dropped or has the bad citations stripped
    before we return the patched answer. This is the enrich-stage
    counterpart to ``citation_validator.validate_grounded_citations`` —
    we keep the constraint on the enrich loop itself so the next-cycle
    verifier never sees orphan citations introduced by enrichment."""
    if not answer:
        return answer

    cited = _cited_ids_in(answer)
    uncited = [
        m for m in mapped
        if m["source_id"] not in cited and m.get("key_findings")
    ]
    if not uncited:
        return answer

    _emit_status(
        events,
        f"Enriching citations ({len(uncited)} uncited sources)...",
    )

    uncited_blocks = []
    for m in uncited:
        findings = "; ".join(m.get("key_findings", []))
        mechanism = (m.get("mechanism") or "").strip()
        effect_size = (m.get("effect_size") or "").strip()
        population = (m.get("population_setting") or "").strip()
        caveats = (m.get("caveats") or "").strip()
        uncited_blocks.append(
            f"[{m['source_id']}] {m.get('title', '')} ({m.get('type', 'kb')})\n"
            f"  Findings: {findings}\n"
            f"  Mechanism: {mechanism or '(not stated)'}\n"
            f"  Effect size: {effect_size or '(not quantified)'}\n"
            f"  Setting: {population or '(not specified)'}\n"
            f"  Caveats: {caveats or '(none)'}"
        )
    uncited_text = "\n\n".join(uncited_blocks)

    prompt = f"""You are patching a research synthesis to ensure ALL relevant sources are cited inline.

Below is the current answer and a list of sources that are NOT yet cited in it. For EACH uncited source, you MUST either:

(a) append `[N]` to an existing bullet that already makes the same claim (only if the addition keeps that bullet at ≤3 citations total), OR
(b) INSERT a NEW short bullet in the most relevant `##` section, starting with `- `, phrased from that source's key findings, ending with `[N]`.

If no existing section fits a source, add it under the section titled `## {CROSS_CUTTING_TITLE}` (create that section at the end if it does not already exist).

Hard rules:
- Every uncited source ID below MUST appear at least once in the patched answer.
- Never stack more than 3 citations on a single bullet — split into multiple bullets if needed.
- Do NOT remove any existing text or existing citations.
- Do NOT rename or reorder existing sections.
- Do NOT add a "Sources" or "References" appendix.
- New bullets must be ONE bullet each, 50-90 words, and must follow the same depth template as the rest of the answer: (what + how/mechanism + magnitude/setting + caveat when noted), ending with `[N]`. Do NOT write one-line shallow bullets like "X is effective [N]" — that is a critical failure.
- Bullet format only — never merge multiple sources into a single paragraph.

Uncited sources to integrate (every one of these must be cited in the patched answer):
{uncited_text}

Current answer:
{answer}

Return ONLY the patched answer (Markdown). No preamble, no explanation."""

    valid_mapped_ids: set[int] = set()
    for m in mapped:
        try:
            valid_mapped_ids.add(int(m.get("source_id")))
        except (TypeError, ValueError):
            continue

    try:
        patched = call_nova_pro(
            prompt,
            system_prompt=(
                "You are a citation-integrity editor. Every uncited source listed "
                "must appear at least once in the patched answer via `[N]`."
            ),
            max_tokens=ENRICH_MAX_TOKENS,
            temperature=0.1,
        )
        patched = patched.strip()
        if not patched or len(patched) < len(answer) * 0.8:
            return answer
        patched, _dropped = _validate_enriched_bullets(
            answer, patched, valid_mapped_ids,
        )
        new_cited = _cited_ids_in(patched)
        # Recompute against valid IDs only — orphan citations on
        # patched bullets are dropped by validate_grounded_citations
        # later; for the enrich-progress check we count valid IDs only.
        new_cited_valid = {c for c in new_cited if c in valid_mapped_ids}
        cited_valid = {c for c in cited if c in valid_mapped_ids}
        if new_cited_valid >= cited_valid and len(new_cited_valid) > len(cited_valid):
            return patched
        if new_cited_valid >= cited_valid:
            return patched
        return answer
    except Exception as e:
        sys.stderr.write(
            f"[synth.enrich] failed ({type(e).__name__}): {e}\n"
        )
        sys.stderr.flush()
        return answer


def assemble_final_sources(mapped: list[dict], answer: str) -> list[dict]:
    """Final source list = only sources actually cited in the answer.

    We previously surfaced every mapped source as "pre-mapped insurance",
    but that caused off-topic sources dropped by the reducer to still appear
    as orphan badges in the UI panel. Showing only cited sources keeps the
    panel aligned with the inline `[N]` tokens and eliminates noise.

    Also acts as a last-line safety net for the citation validator: any
    `[N]` token in the answer whose N is NOT a mapped source_id is
    silently ignored here (it cannot produce a panel entry because there
    is no mapped row to source it from). The grounded validator should
    have stripped these earlier; this keeps the panel clean even if the
    validator missed something.
    """
    cited = _cited_ids_in(answer)
    valid_mapped_ids = set()
    for m in mapped:
        try:
            valid_mapped_ids.add(int(m.get("source_id")))
        except (TypeError, ValueError):
            continue
    cited = {c for c in cited if c in valid_mapped_ids}

    sources: list[dict] = []
    for m in mapped:
        if m["source_id"] not in cited:
            continue
        entry = {
            "id": str(m["source_id"]),
            "title": m.get("title", ""),
        }
        if m.get("type") == "web" and m.get("url"):
            entry["url"] = m["url"]
        elif m.get("s3_key"):
            entry["s3_key"] = m["s3_key"]
        sources.append(entry)
    return sources


def _concise_synthesis(
    query: str,
    retrieved_chunks: list[dict],
    web_results: list[dict],
    web_page_texts: dict,
    events: list[dict],
    t0: float,
    resolved_query: str = "",
    critic_feedback: str = "",
) -> dict:
    """Fast single-call synthesis for simple / real-time / single-fact queries.

    Produces a 2-4 sentence answer with 1-3 inline [N] citations, bypassing
    decomposition, map, and reduce. Uses only the top 3 web sources (or top
    KB chunks if no web) since simple queries don't benefit from 28 sources."""
    _emit_status(events, "Writing concise answer...")

    web_sources = prep_web_sources(web_results, web_page_texts, 3)
    for i, s in enumerate(web_sources, start=1):
        s["source_id"] = i

    snippet_roster: list[str] = []
    for r in web_results[:10]:
        t = r.get("title", "")
        u = r.get("url", "")
        sn = (r.get("snippet") or "").strip()
        if sn:
            snippet_roster.append(f"- {t} ({u}): {sn}")
    snippet_text = "\n".join(snippet_roster) if snippet_roster else "(no additional snippets)"

    source_blocks: list[str] = []
    for s in web_sources:
        snippet = (s.get("snippet") or "").strip()
        page_text = (s.get("page_text") or "").strip()[:2500]
        parts = []
        if snippet:
            parts.append(f"  Search snippet: {snippet}")
        if page_text:
            parts.append(f"  Page text (from web_page_read): {page_text}")
        if not parts:
            parts.append("  (no extracted content)")
        source_blocks.append(
            f"[{s['source_id']}] {s.get('title', '')}\n"
            f"  URL: {s.get('url', '')}\n" + "\n".join(parts)
        )

    if not source_blocks and retrieved_chunks:
        diversified = diversify_chunks(retrieved_chunks)[:3]
        for i, c in enumerate(diversified, start=1):
            source_blocks.append(
                f"[{i}] {c.get('doc_title', 'Unknown')}\n"
                f"  Content: {c.get('chunk_text', c.get('text_preview', ''))[:2000]}"
            )

    sources_text = "\n\n".join(source_blocks) if source_blocks else "(no sources)"

    effective_query = resolved_query.strip() if resolved_query and resolved_query.strip() else query
    followup_note = ""
    if resolved_query and resolved_query.strip().lower() != query.strip().lower():
        followup_note = (
            f'\n\nThe user\'s literal message was "{query}" — a follow-up that '
            f'inherits context from the prior conversation. Interpret it as: '
            f'"{effective_query}". Answer the expanded form, but phrase the '
            f'response conversationally so it reads as a natural continuation '
            f'of the prior turn.'
        )

    prompt = f"""{critic_feedback}Answer this short factual question in 2-4 concise sentences using the sources below.

Question: {effective_query}{followup_note}

Primary sources (numbered — cite these inline as `[N]`):
{sources_text}

Additional search snippets (for extracting concrete numbers when the primary page_text is ambiguous — cite by matching URL to the primary source above):
{snippet_text}

Rules:
- Write 2-4 sentences. No bullets. No sections. No headings.
- Use 1-3 inline `[N]` citations total, placed after the facts they support.
- Never stack 3+ citations in a row — `[A][B][C]` is forbidden.
- Lead with the direct answer. Include a concrete data point (number, unit, time) in the first sentence.
- FALLBACK RULE: Some pages (e.g. Yahoo Finance, investor.apple.com) are JavaScript-rendered, so web_page_read may return navigation/footer text instead of the live value. If the primary page_text is ambiguous or missing the specific number, EXTRACT the number from the "Additional search snippets" above (which come from Google/Bing cache and usually quote the current price or temperature) and cite whichever primary source URL matches that snippet.
- ABSOLUTE PROHIBITION: Never reply with "visit [site] directly" or "for the most accurate value, go to…" as the answer. If any source — snippet or page — contains a concrete number, REPORT THAT NUMBER. Deflection is a failure.
- If sources disagree (e.g. different values across platforms), briefly note the range: e.g. "around $270 (Robinhood, TradingView) to $272 (Yahoo)".
- Do NOT include a Sources/References appendix — the UI renders sources separately."""

    try:
        answer = call_nova_pro(
            prompt,
            system_prompt=(
                "You are a precise research assistant. Answer short factual "
                "questions in 2-4 sentences with 1-3 inline [N] citations."
            ),
            max_tokens=600,
            temperature=0.2,
        ).strip()
    except Exception as e:
        sys.stderr.write(f"[synth.concise] failed: {e}\n")
        answer = ""

    if not answer:
        answer = "I couldn't assemble a confident answer from the available sources. Please try rephrasing."

    answer = _strip_lead_label(answer)
    answer, displaced = _trim_citation_bombs(answer, max_per_clump=2)

    cited_ids = _cited_ids_in(answer)

    sources: list[dict] = []
    for s in web_sources:
        sources.append({
            "id": str(s["source_id"]),
            "title": s.get("title", ""),
            "url": s.get("url", ""),
        })

    elapsed = int((time.time() - t0) * 1000)
    sys.stderr.write(
        f'[synth.concise] query="{query[:80]}" web_sources={len(web_results)} '
        f'cited={len(cited_ids)} answer_chars={len(answer)} '
        f'elapsed_ms={elapsed}\n'
    )
    sys.stderr.flush()

    return {
        "answer": answer,
        "sources": sources,
        "mapped_sources": [],
        "sub_questions": [query],
        "pending_events": events,
    }


def synthesize_node(state: DecipherAgentState) -> dict:
    """LangGraph node: run the full map-reduce synthesis pipeline."""
    events: list[dict] = []
    t0 = time.time()

    query = state.get("query", "")
    resolved_query = state.get("resolved_query", "") or ""
    effective_query = resolved_query.strip() if resolved_query.strip() else query
    outline_hints = state.get("outline_hints", []) or []
    retrieved_chunks = state.get("retrieved_chunks", []) or []
    web_results = state.get("web_results", []) or []
    deep_read_texts = state.get("deep_read_texts", {}) or {}
    web_page_texts = state.get("web_page_texts", {}) or {}

    critic_issues = state.get("critic_issues", []) or []
    in_refinement = bool(critic_issues)
    critic_feedback = _format_critic_feedback(critic_issues) if in_refinement else ""
    existing_mapped = state.get("mapped_sources", []) or []
    existing_sub_questions = state.get("sub_questions", []) or []

    if in_refinement:
        _emit_status(
            events,
            f"Re-synthesizing with {len(critic_issues)} critic issue(s) to address",
        )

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

    if (
        not retrieved_chunks
        and not web_results
        and not deep_read_texts
        and not web_page_texts
    ):
        fallback_answer = (
            "I wasn't able to gather enough information to answer this question. "
            "Please try rephrasing or providing more detail."
        )
        return {
            "answer": fallback_answer,
            "sources": [],
            "pending_events": events,
            "critic_issues": [],
        }

    query_type = state.get("query_type", "")
    if query_type in ("simple_fact", "realtime"):
        result = _concise_synthesis(
            query, retrieved_chunks, web_results, web_page_texts, events, t0,
            resolved_query=resolved_query,
            critic_feedback=critic_feedback,
        )
        result["critic_issues"] = []
        return result

    rewrite_only = (
        in_refinement
        and existing_mapped
        and existing_sub_questions
        and not any(
            str(i.get("suggested_action", "")).startswith(("search_web:", "search_kb:"))
            for i in critic_issues
        )
    )

    if rewrite_only:
        _emit_status(events, "Rewriting answer with existing evidence (no new retrieval)")
        sub_questions = existing_sub_questions
        mapped = existing_mapped
    else:
        sub_questions = decompose_query(effective_query, outline_hints, events)

        diversified = diversify_chunks(retrieved_chunks)
        grouped = group_chunks_by_doc(diversified)
        kb_docs = rank_docs(grouped, MAX_KB_DOCS)

        # Prepend upload docs so they always survive the MAX_KB_DOCS cap and
        # get cited first. The map stage will still drop them if the mapper
        # judges them off-topic — but for "explain this upload" queries the
        # upload IS the topic, so it will be highly relevant.
        if upload_docs:
            existing_keys = {d.get("s3_key") for d in kb_docs}
            new_upload_docs = [
                d for d in upload_docs if d.get("s3_key") not in existing_keys
            ]
            kb_docs = new_upload_docs + kb_docs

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
            kb_docs, web_sources, sub_questions, effective_query, deep_read_texts, events,
        )

    if not mapped:
        fallback = (
            "I gathered information but none of the sources proved directly relevant "
            "to your question after analysis. Please try a more specific query."
        )
        elapsed = int((time.time() - t0) * 1000)
        sys.stderr.write(
            f'[synth] query="{query[:80]}" kb_chunks={len(retrieved_chunks)} '
            f'web_sources={len(web_results)} '
            f'mapped=0 cited=0 enriched_added=0 elapsed_ms={elapsed}\n'
        )
        return {
            "answer": fallback,
            "sources": [],
            "mapped_sources": [],
            "sub_questions": sub_questions,
            "pending_events": events,
            "critic_issues": [],
        }

    answer = run_reduce_stage(
        effective_query, sub_questions, mapped, events,
        critic_feedback=critic_feedback,
    )

    bomb_displaced: set[int] = set()
    if not answer:
        answer = (
            "I was unable to synthesize a final answer from the retrieved sources. "
            "Please try rephrasing."
        )
        enriched_added = 0
    else:
        answer = _strip_lead_label(answer)
        answer, bomb_displaced = _trim_citation_bombs(answer, max_per_clump=2)
        if bomb_displaced:
            _emit_status(
                events,
                f"Trimmed {len(bomb_displaced)} piled-up citation(s) from bulleted bombs",
            )
        cited_before = _cited_ids_in(answer)
        answer = run_enrich_stage(answer, mapped, events)
        answer = _strip_lead_label(answer)
        answer, _ = _trim_citation_bombs(answer, max_per_clump=2)
        cited_after = _cited_ids_in(answer)
        enriched_added = max(0, len(cited_after) - len(cited_before))
        # Grounded citation validator: drop any [N] not in mapped_sources.
        # No fact_registry on the legacy synthesize_node path so we only
        # enforce the orphan-citation rule here.
        answer, citation_stats = validate_grounded_citations(answer, mapped)
        if citation_stats["orphan_dropped"]:
            _emit_status(
                events,
                f"Pruned {citation_stats['orphan_dropped']} ungrounded citation(s)",
            )
        answer_before_strip = answer
        answer = _strip_empty_sections(answer)
        if answer != answer_before_strip:
            _emit_status(events, "Removed empty/unfilled section placeholders")

    sources = assemble_final_sources(mapped, answer)
    elapsed = int((time.time() - t0) * 1000)
    cited = _cited_ids_in(answer)

    sys.stderr.write(
        f'[synth] query="{query[:80]}" kb_chunks={len(retrieved_chunks)} '
        f'web_sources={len(web_results)} '
        f'mapped={len(mapped)} cited={len(cited)} '
        f'enriched_added={enriched_added} bomb_displaced={len(bomb_displaced)} '
        f'rewrite_only={rewrite_only} elapsed_ms={elapsed}\n'
    )
    sys.stderr.flush()

    return {
        "answer": answer,
        "sources": sources,
        "mapped_sources": mapped,
        "sub_questions": sub_questions,
        "pending_events": events,
        "critic_issues": [],
    }
