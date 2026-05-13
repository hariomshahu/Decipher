"""
Agent node -- the ReAct "brain" of the Decipher Agent.

Calls Nova Pro with the full conversation context and tool results.
The LLM decides either to call more tools or produce a final answer.
"""

from __future__ import annotations

import json
import sys
import uuid

import re

from app.services.llm import call_nova_pro, parse_json_response
from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.prompts import (
    build_system_prompt,
    build_agent_prompt,
)
from app.services.decipher_agent.classifier import classify_query

MAX_ITERATIONS = 5
MAX_REFINEMENT_TOOL_CALLS = 2


_RECLASSIFY_RE = re.compile(r"^reclassify:([a-z_]+)", re.IGNORECASE)


def _format_critic_issues(issues: list[dict]) -> str:
    """Render critic issues as a numbered bullet list for the LLM prompt."""
    lines: list[str] = []
    for i, issue in enumerate(issues, start=1):
        itype = issue.get("type", "")
        desc = issue.get("description", "")
        action = issue.get("suggested_action", "")
        lines.append(f"  {i}. ({itype}) {desc}  → suggested action: {action}")
    return "\n".join(lines) if lines else "  (none)"


def _apply_reclassification(
    issues: list[dict],
    current_type: str,
    current_requires_kb: bool,
) -> tuple[str, bool, bool]:
    """If critic requested reclassification, update query_type + requires_kb.

    Returns (new_type, new_requires_kb, changed).
    """
    for issue in issues:
        if issue.get("type") != "wrong_classification":
            continue
        action = str(issue.get("suggested_action", ""))
        m = _RECLASSIFY_RE.match(action)
        if not m:
            continue
        new_type = m.group(1).lower()
        if new_type not in ("conversational", "realtime", "simple_fact", "research"):
            continue
        if new_type == "research":
            return new_type, True, True
        if new_type in ("simple_fact", "realtime"):
            return new_type, False, True
        return new_type, current_requires_kb, True
    return current_type, current_requires_kb, False

_REALTIME_QUERY_RE = re.compile(
    r'\b(current weather|weather today|weather now|weather in|'
    r'stock price|live score|right now|current temperature|'
    r'today.s weather|forecast today)\b',
    re.IGNORECASE,
)

_SIMPLE_FACT_RE = re.compile(
    r'^\s*(what\s+is|what.s|who\s+is|who.s|when\s+is|when.s|where\s+is|where.s|'
    r'how\s+much|how\s+many|how\s+old|how\s+tall|how\s+far|'
    r'define|meaning\s+of|temperature|weather|price\s+of)\b',
    re.IGNORECASE,
)


def _is_simple_query(query: str) -> bool:
    """Simple / real-time / single-fact questions get a direct short answer
    instead of the full map-reduce synthesis pipeline."""
    if _REALTIME_QUERY_RE.search(query):
        return True
    if _SIMPLE_FACT_RE.match(query) and len(query.split()) <= 12:
        return True
    return False


def _normalize_title(title: str) -> str:
    """Lowercase, strip whitespace and trailing ellipsis for fuzzy matching."""
    t = title.strip().lower().rstrip(".")
    if t.endswith("..."):
        t = t[:-3]
    return t


_CITATION_RE = re.compile(r"\[(\d+)\]")


def _align_sources_with_citations(
    answer: str,
    llm_sources: list[dict],
    accumulated_sources: list[dict],
) -> list[dict]:
    """Guarantee that every `[N]` in `answer` has a corresponding source at
    position N-1 in the returned list.

    Nova sometimes writes inline `[N]` but forgets to include source N in the
    JSON `sources` array, leaving the UI panel misaligned. This function:
      1. Starts from `llm_sources` (what Nova wrote)
      2. For any cited `[N]` not covered, pads using `accumulated_sources`
         (everything the tools actually retrieved)
      3. Ensures the final list length >= max cited ID
    """
    sources = [dict(s) for s in llm_sources]
    cited_ids = sorted({int(m) for m in _CITATION_RE.findall(answer)})
    if not cited_ids:
        return sources

    max_cited = cited_ids[-1]
    if max_cited <= len(sources):
        return sources

    used_urls = {s.get("url") for s in sources if s.get("url")}
    used_keys = {s.get("s3_key") for s in sources if s.get("s3_key")}
    used_titles = {_normalize_title(s.get("title", "")) for s in sources if s.get("title")}
    fill_queue = [
        s for s in accumulated_sources
        if (s.get("url") and s.get("url") not in used_urls)
        or (s.get("s3_key") and s.get("s3_key") not in used_keys)
        or (s.get("title") and _normalize_title(s.get("title", "")) not in used_titles)
    ]

    while len(sources) < max_cited and fill_queue:
        candidate = dict(fill_queue.pop(0))
        sources.append(candidate)

    while len(sources) < max_cited:
        sources.append({
            "id": str(len(sources) + 1),
            "title": f"(source {len(sources) + 1} not recorded)",
        })

    for i, s in enumerate(sources, start=1):
        s["id"] = str(i)

    return sources


def _merge_sources(
    answer: str,
    llm_sources: list[dict],
    accumulated_sources: list[dict],
) -> list[dict]:
    """Merge Nova's declared sources with accumulated tool results, enriching
    KB entries with s3_key from title matches, then align with inline
    citations so every [N] resolves to a panel entry.

    This function is used for the direct `final_answer` path (conversational
    replies + simple_fact/realtime quick answers). Research answers go
    through the synthesize sub-graph which owns its own source assembly.
    """
    kb_by_title: dict[str, dict] = {}
    if accumulated_sources:
        for src in accumulated_sources:
            s3_key = src.get("s3_key", "")
            if s3_key:
                title = src.get("title", src.get("doc_title", ""))
                if title:
                    kb_by_title[_normalize_title(title)] = src

    enriched: list[dict] = []
    for src in llm_sources:
        src = dict(src)
        title_norm = _normalize_title(src.get("title", ""))
        if not src.get("s3_key") and title_norm in kb_by_title:
            src["s3_key"] = kb_by_title[title_norm]["s3_key"]
            if "url" in src and src.get("s3_key"):
                del src["url"]
        enriched.append(src)

    return _align_sources_with_citations(answer, enriched, accumulated_sources)


def agent_node(state: DecipherAgentState) -> dict:
    """
    The agent LLM node. Examines state and decides:
      - tool_calls -> route to tool_executor
      - final_answer -> route to followups/END
    """
    iteration = state.get("iteration", 0)
    query = state.get("query", "")
    history_summary = state.get("history_summary", "")
    uploaded_files = state.get("uploaded_files", [])
    messages = state.get("messages", [])

    query_type = state.get("query_type", "")
    resolved_query = state.get("resolved_query", "")
    requires_kb = state.get("requires_kb", True)
    intent_plan = state.get("intent_plan", {}) or {}
    planner_populated = bool(intent_plan)
    classified_this_turn = False

    critic_issues = state.get("critic_issues", []) or []
    refinement_cycle = int(state.get("refinement_cycles", 0) or 0)
    in_refinement = bool(critic_issues)

    reclassified = False
    if in_refinement:
        new_type, new_req_kb, reclassified = _apply_reclassification(
            critic_issues, query_type, requires_kb
        )
        if reclassified:
            sys.stderr.write(
                f"[agent.refine] reclassified query_type: {query_type} -> {new_type} "
                f"(requires_kb {requires_kb} -> {new_req_kb})\n"
            )
            sys.stderr.flush()
            query_type = new_type
            requires_kb = new_req_kb

    if iteration == 0 and not query_type and not planner_populated:
        query_type, _reason, resolved_query, requires_kb = classify_query(
            query, history_summary
        )
        if not resolved_query and query_type != "conversational":
            resolved_query = query
        classified_this_turn = True
    elif iteration == 0 and planner_populated and not resolved_query:
        resolved_query = query if query_type != "conversational" else ""

    upload_summaries = ""
    if uploaded_files:
        parts = []
        for uf in uploaded_files:
            fname = uf.get("filename", "unknown")
            fid = uf.get("file_id", uf.get("id", ""))
            parts.append(f"- {fname} (id: {fid})")
        upload_summaries = "\n".join(parts)

    tool_results = []
    for msg in messages:
        if msg.get("role") == "tool_result":
            tool_results.append(msg)

    force_answer = iteration >= MAX_ITERATIONS
    user_prompt = build_agent_prompt(
        query=query,
        history_text=history_summary,
        upload_summaries=upload_summaries,
        tool_results=tool_results if tool_results else None,
        tool_policy=state.get("tool_policy") or None,
        coverage_matrix=state.get("coverage_matrix") or None,
    )

    if (
        iteration == 0
        and resolved_query
        and query_type not in ("conversational",)
        and resolved_query.strip().lower() != query.strip().lower()
    ):
        user_prompt += (
            f'\n\n[Context-resolved query]: The user\'s latest message "{query}" is '
            f"a follow-up that inherits context from the prior conversation. The "
            f'self-contained form is: "{resolved_query}". Use this expanded form '
            f"for any tool-call inputs (web_search query, knowledge_base_search "
            f"query). Respond in natural conversation so the user sees a seamless "
            f"continuation of their prior turn."
        )

    if force_answer:
        user_prompt += (
            "\n\nIMPORTANT: You have reached the maximum number of tool-calling "
            "rounds. You MUST now hand off to the synthesizer with "
            '{"ready_to_synthesize": true, "outline_hints": [...]} using whatever '
            "information you have gathered. Do NOT call more tools."
        )
    elif in_refinement:
        search_actions = [
            str(i.get("suggested_action", "")) for i in critic_issues
            if str(i.get("suggested_action", "")).startswith(("search_web:", "search_kb:"))
        ]
        needs_new_evidence = bool(search_actions)
        issues_block = _format_critic_issues(critic_issues)
        if reclassified:
            user_prompt += (
                f"\n\n[Refinement cycle {refinement_cycle}/2 — reclassification] "
                f"The critic detected that the earlier classification was wrong. "
                f"The query has been reclassified to `{query_type}` "
                f"(requires_kb={requires_kb}). Start fresh for this query type: "
                f"either emit the correct tool_calls for this classification, or "
                f"produce the final_answer directly if the existing tool results "
                f"already cover it.\n\nCritic issues:\n{issues_block}"
            )
        elif needs_new_evidence:
            targets = "\n".join(f"  - {a}" for a in search_actions)
            user_prompt += (
                f"\n\n[Refinement cycle {refinement_cycle}/2 — targeted retrieval] "
                f"The critic found specific gaps in the previous answer. Your ONLY "
                f"job this turn is to emit AT MOST {MAX_REFINEMENT_TOOL_CALLS} new "
                f"tool_call(s) that address these gaps:\n{targets}\n\n"
                f"Rules:\n"
                f"- Use `web_search` for `search_web:<query>` actions and "
                f"`knowledge_base_search` for `search_kb:<query>` actions.\n"
                f"- Use the exact query string after the colon as the tool input.\n"
                f"- Do NOT re-search topics already covered by previous results.\n"
                f"- Do NOT produce a final_answer this turn — after the tools "
                f"return, the system will hand off to the synthesizer, which will "
                f"integrate the new evidence with existing sources.\n\n"
                f"Full critic issue list:\n{issues_block}"
            )
        else:
            user_prompt += (
                f"\n\n[Refinement cycle {refinement_cycle}/2 — rewrite only] "
                f"The critic found issues that can be fixed WITHOUT new retrieval. "
                f"Rewrite the final_answer using ONLY evidence already gathered "
                f"(do NOT call any tools). Address these issues:\n{issues_block}\n\n"
                f"Return JSON with `final_answer` and `sources` directly. Your "
                f"sources array must only reference sources that actually appear "
                f"in prior tool results. Remove any inline `[N]` that doesn't map "
                f"to a real source."
            )
    elif iteration == 0 and query_type == "conversational":
        user_prompt += (
            "\n\nNote: The router classified this query as CONVERSATIONAL "
            "(greeting, thanks, small talk, or meta-question). Do NOT call any "
            "tools. Return a short, friendly `final_answer` (1-3 sentences) "
            'with `"sources": []`.'
        )
    elif iteration == 0 and query_type in ("simple_fact", "realtime"):
        # Trivial-no-retrieval shortcut: when the planner marks a
        # simple_fact query as `requires_retrieval=false` (pure
        # arithmetic, named constants, stable definitions), skip the
        # forced web_search and answer directly from model knowledge.
        # This mirrors the conversational-branch pattern above and
        # prevents irrelevant pages (e.g. a YouTube fraction-math
        # video for "what is 2+3") from being cited as sources.
        # `realtime` always requires retrieval, so this shortcut is
        # gated to simple_fact only — and the planner's normalization
        # already forces requires_retrieval=true on every other intent
        # plus on simple_fact when DECIPHER_DIRECT_ANSWER_TRIVIAL=0.
        requires_retrieval = bool(intent_plan.get("requires_retrieval", True))
        if query_type == "simple_fact" and not requires_retrieval:
            user_prompt += (
                "\n\nNote: The router classified this query as a TRIVIAL "
                "SIMPLE_FACT (e.g. arithmetic, a named constant, or a "
                "stable definition the model knows reliably). Do NOT "
                "call any tools. Answer directly from your own knowledge "
                "in 1-3 sentences and return `\"sources\": []`. Do NOT "
                "fabricate citations — if you cannot answer confidently "
                "without retrieval, respond with a brief disclaimer and "
                "still return `\"sources\": []`."
            )
        else:
            search_target = resolved_query or query
            followup_note = ""
            if resolved_query and resolved_query.strip().lower() != query.strip().lower():
                followup_note = (
                    f'\n\nThe user\'s latest message ("{query}") is a follow-up that '
                    f"inherits context from the prior conversation. Treat it as: "
                    f'"{resolved_query}". Use THIS expanded form for your web_search '
                    "query — do NOT search the raw follow-up verbatim."
                )
            user_prompt += (
                f"\n\nNote: The router classified this query as {query_type.upper()}. "
                f'In this first turn, call web_search with query="{search_target}" '
                "(and for realtime, plan to call web_page_read on the top URL in the "
                "next turn). Do NOT call knowledge_base_search for this kind of query "
                "— the answer should come from live/authoritative web sources only."
                f"{followup_note}"
            )
    elif iteration == 0 and query_type == "research":
        search_target = resolved_query or query
        is_followup = (
            resolved_query
            and resolved_query.strip().lower() != query.strip().lower()
        )
        followup_note = ""
        if is_followup:
            followup_note = (
                f'\n\nThe user\'s latest message ("{query}") is a follow-up that '
                f"inherits context from the prior conversation. Treat it as: "
                f'"{resolved_query}". Use THIS expanded form as the input to the '
                "search(es) — do NOT search the raw follow-up verbatim, and do NOT "
                "just re-read a URL from the previous turn's sources. The user "
                "wants fresh retrieval on this specific subtopic."
            )
        upload_primary = bool(intent_plan.get("upload_primary"))
        if upload_primary and uploaded_files:
            # Upload-anchored path. Always call upload_analyzer once per
            # attached file. When the user asked for depth ("in detail",
            # "elaborate") OR the upload is in a domain the KB covers
            # (USAID dev topics), ADDITIONALLY run KB + web search on a
            # topic extracted from the upload preview — so the writer has
            # outside context to draw on. KB/web queries intentionally
            # avoid the filename (filenames collide with unrelated KB
            # docs) and use preview-derived topic words instead.
            file_specs: list[tuple[str, str]] = []
            for uf in uploaded_files:
                fid = (uf.get("file_id") or uf.get("id") or "").strip()
                fname = (uf.get("filename") or "").strip()
                if fid:
                    file_specs.append((fid, fname or fid))
            names = [fname for _fid, fname in file_specs]
            names_hint = ", ".join(names[:5]) or "the attached file"

            upload_depth = (intent_plan.get("upload_depth") or "concise").lower()
            upload_in_domain = bool(intent_plan.get("upload_in_domain"))
            # Augmentation tiers (decoupled from depth — KB lookup is
            # gated purely on whether the upload is in-domain, because
            # off-domain KB hits bring noise no matter the depth):
            #   - in-domain  → KB + web (full enrichment).
            #   - off-domain → web only (no KB at any depth, to avoid
            #     filename collisions and irrelevant cross-references).
            augment_with_kb_and_web = bool(upload_in_domain)
            augment_with_web_only = (
                not augment_with_kb_and_web and len(uploaded_files) >= 1
            )
            augment_with_external = (
                augment_with_kb_and_web or augment_with_web_only
            )

            preview_topic = ""
            if augment_with_external:
                preview_tokens: list[str] = []
                for uf in uploaded_files:
                    pv = (uf.get("text_preview") or "").strip()
                    if pv:
                        preview_tokens.append(pv[:200])
                preview_topic = " ".join(preview_tokens)[:260].strip()

            upload_lines = [
                f'  - upload_analyzer with {{"file_id": "{fid}", '
                f'"question": "{search_target}"}}  # {fname}'
                for fid, fname in file_specs
            ]
            extra_lines: list[str] = []
            if augment_with_kb_and_web and preview_topic:
                safe_topic = preview_topic.replace('"', "'")[:200]
                extra_lines.append(
                    f'  - knowledge_base_search with '
                    f'query="{safe_topic}"  # related USAID docs'
                )
                extra_lines.append(
                    f'  - web_search with '
                    f'query="{safe_topic}"  # related external sources'
                )
            elif augment_with_web_only and preview_topic:
                safe_topic = preview_topic.replace('"', "'")[:200]
                extra_lines.append(
                    f'  - web_search with '
                    f'query="{safe_topic}"  # external context for off-domain upload'
                )

            all_lines = upload_lines + extra_lines
            total_calls = len(all_lines)

            if total_calls == 1 and not extra_lines:
                fid, _ = file_specs[0]
                calls_text = (
                    f'one tool_call only — upload_analyzer with '
                    f'{{"file_id": "{fid}", "question": "{search_target}"}}'
                )
            else:
                calls_text = (
                    f"emit {total_calls} PARALLEL tool_calls in this "
                    f"SAME turn:\n" + "\n".join(all_lines)
                )

            depth_note = ""
            if augment_with_kb_and_web:
                if upload_depth == "detailed":
                    depth_note = (
                        " The user asked for DEPTH on an upload, so ALSO "
                        "run KB + web search on the upload's topic. Use "
                        "KB/web ONLY to enrich or contextualize the "
                        "upload — never let them override what the file "
                        "itself says. If KB/web results are clearly off-"
                        "topic (filename collision, unrelated domain), "
                        "the synthesizer will ignore them."
                    )
                else:
                    depth_note = (
                        " The upload looks in-domain, so ALSO run a light "
                        "KB + web probe on the upload's topic to find "
                        "related evidence. The file is still the primary "
                        "anchor — only cite KB/web if clearly on-topic."
                    )
            elif augment_with_web_only:
                if upload_depth == "detailed":
                    depth_note = (
                        " The upload is off-domain for our USAID KB, so "
                        "do NOT call knowledge_base_search at all "
                        "(filenames collide with unrelated KB docs and "
                        "off-domain hits would dilute the answer). DO "
                        "call web_search on the preview topic — the user "
                        "asked for depth, so the writer will use the web "
                        "results LIBERALLY to elaborate on each topic "
                        "the file covers (definitions, how things work, "
                        "comparable tools, background). The file is "
                        "always the subject; web is the elaboration "
                        "layer."
                    )
                else:
                    depth_note = (
                        " The upload is off-domain for our USAID KB, so "
                        "do NOT call knowledge_base_search (filenames "
                        "collide with unrelated KB docs). DO call "
                        "web_search on the preview topic to enrich the "
                        "file summary with external context "
                        "(definitions, comparable tools, background). "
                        "The file remains the primary anchor — only "
                        "cite the web for context the file doesn't cover."
                    )
            else:
                depth_note = (
                    " Do NOT call knowledge_base_search — short upload-"
                    "anchored queries do not carry enough signal to "
                    "search the KB, and filenames frequently collide "
                    "with unrelated KB documents. Do NOT call web_search "
                    "either — the answer must come from the attached "
                    "file(s)."
                )

            user_prompt += (
                f"\n\nNote: The user attached {len(file_specs)} document"
                f"{'s' if len(file_specs) != 1 else ''} "
                f"({names_hint}). MANDATORY first turn: {calls_text}."
                f"{depth_note}"
                " After the tool_call(s) return, hand off to the "
                "synthesizer with `ready_to_synthesize: true` and "
                "outline_hints drawn from what the document(s) "
                "actually cover."
                f"{followup_note}"
            )
        elif requires_kb:
            answer_style = (intent_plan.get("answer_style") or "").strip().lower()
            if answer_style == "recommendation":
                # Recommendation pivot: the planner classified this as a
                # project-grounded recommendation request (specific
                # context + intervention question). Mandate a 3-call
                # parallel — KB + web + intervention_finder — so the
                # writer has cross-project evidence in addition to the
                # raw retrieval. The intervention_finder tool is the
                # specialist that synthesizes "what worked, where, with
                # what evidence strength" from prior projects, which is
                # exactly what the recommendation framing needs.
                # Inputs for intervention_finder are extracted from the
                # resolved_query: ``area`` is the topic verb (e.g.
                # "malnutrition interventions"), ``context`` is the
                # geo/population qualifier when present.
                user_prompt += (
                    f"\n\nNote: The router classified this query as RESEARCH and "
                    f"flagged it as a RECOMMENDATION request grounded in the USAID "
                    f"development knowledge base. MANDATORY first turn: call THREE "
                    f"tools in PARALLEL — \n"
                    f'  - knowledge_base_search with query="{search_target}"\n'
                    f'  - web_search with query="{search_target}"\n'
                    f'  - intervention_finder with input={{"area": "{search_target}", '
                    f'"context": "<extract the country/region/population from the '
                    f'query, or empty string>", "outcome": "<the desired outcome, '
                    f'or empty string>"}}\n'
                    "This is required even when the query is a short follow-up; do "
                    "NOT skip any of the three calls and do NOT call web_page_read "
                    "alone. After the results return, the system will auto-deep-read "
                    "top KB docs and auto-fetch top web pages, then you hand off to "
                    "the synthesizer with `ready_to_synthesize: true` and 3-5 "
                    "outline_hints framed as recommendation buckets (treatment, "
                    "prevention, community-based, etc.). Your ONLY job this turn is "
                    "to emit those THREE tool_calls."
                    f"{followup_note}"
                )
            else:
                user_prompt += (
                    f"\n\nNote: The router classified this query as RESEARCH and "
                    f"flagged it as in-domain for the USAID development knowledge "
                    f"base. MANDATORY first turn: call BOTH tools in parallel — "
                    f'knowledge_base_search with query="{search_target}" AND '
                    f'web_search with query="{search_target}". This is required even '
                    "when the query is a short follow-up; do NOT skip searches and do "
                    "NOT call web_page_read alone. After the results return, the "
                    "system will auto-deep-read top KB docs and auto-fetch top web "
                    "pages, then you hand off to the synthesizer with "
                    "`ready_to_synthesize: true` and 3-5 outline_hints. Your ONLY "
                    "job this turn is to emit those two tool_calls."
                    f"{followup_note}"
                )
        else:
            user_prompt += (
                f"\n\nNote: The router classified this query as RESEARCH but "
                f"flagged it as OUTSIDE the USAID development KB domain "
                f"(e.g. stocks, consumer tech, sports, finance, pop culture). "
                f"MANDATORY first turn: call web_search with "
                f'query="{search_target}". Do NOT call knowledge_base_search — '
                "the KB contains only international development material and "
                "would return irrelevant sources. After the results return, the "
                "system will auto-fetch the top web pages, then you hand off to "
                "the synthesizer with `ready_to_synthesize: true` and 3-5 "
                "outline_hints. Your ONLY job this turn is to emit the web_search "
                "tool_call."
                f"{followup_note}"
            )
    elif tool_results:
        has_web_page_read = any(
            tr.get("tool_name") == "web_page_read" for tr in tool_results
        )
        is_realtime = query_type == "realtime"
        is_simple = query_type in ("simple_fact", "realtime")

        if is_realtime and not has_web_page_read:
            user_prompt += (
                f"\n\nNote: This is iteration {iteration + 1} of {MAX_ITERATIONS}. "
                "IMPORTANT: This is a real-time data query (classifier verdict). "
                "The web_search snippets are likely STALE. You MUST call "
                "web_page_read on the most relevant URL from the web_search "
                "results to get ACTUAL current data before producing your "
                "final_answer. Do NOT answer using only search snippets."
            )
        elif is_simple:
            user_prompt += (
                f"\n\nNote: This is iteration {iteration + 1} of {MAX_ITERATIONS}. "
                f"This is a SIMPLE / FACTUAL question (classifier verdict: "
                f"{query_type}). Do NOT hand off to the synthesizer. Instead, "
                "return a direct `final_answer` of 2-4 concise sentences.\n\n"
                "HARD RULES for this answer:\n"
                "1. Lead with a concrete number/value/fact from the tool results. "
                "Never reply with 'visit X for the price' or 'check site Y for current data' — "
                "that is a failed answer. If ANY source (search snippet OR page text) "
                "contains a concrete number, you MUST extract and report it.\n"
                "2. Stock/weather/score pages are often JavaScript-rendered, so "
                "web_page_read may return only navigation text. In that case, use "
                "the web_search snippets which typically quote the current value "
                "from Google/Bing cache. Cite whichever source's URL best matches "
                "the extracted value.\n"
                "3. Use 1-3 inline `[N]` citations. Never stack 3+ citations.\n"
                "4. Your `sources` array MUST contain every source you cite inline, "
                "and array position (1-indexed) MUST equal the `[N]` number.\n"
                "5. If sources disagree (e.g. 3 platforms show different prices), "
                "briefly note the range, e.g. 'around $270 across CNBC and TradingView [1][2]'.\n"
                "6. Return JSON with `final_answer` and `sources` fields now. No "
                "sections, no bullets, no sub-questions."
            )
        else:
            user_prompt += (
                f"\n\nNote: This is iteration {iteration + 1} of {MAX_ITERATIONS}. "
                f"You have results from {len(tool_results)} tool call(s). The system "
                "has already auto-deep-read the top KB documents and auto-fetched the top "
                "authoritative web pages. You now have everything you need. Hand off to the "
                'synthesizer with {"ready_to_synthesize": true, "outline_hints": [...]} '
                "providing 3-5 distinct angles the final answer should cover. Do NOT repeat "
                "searches. Do NOT write the final prose yourself."
            )

    def _finalize(out: dict) -> dict:
        """Attach refinement-related state fields to every agent return."""
        if in_refinement:
            out["critic_issues"] = []
        if reclassified:
            out["query_type"] = query_type
            out["resolved_query"] = resolved_query
            out["requires_kb"] = requires_kb
        return out

    system_prompt = build_system_prompt()

    try:
        raw_response = call_nova_pro(
            user_prompt,
            system_prompt=system_prompt,
            max_tokens=5000,
            temperature=0.5,
        )
    except Exception as e:
        sys.stderr.write(f"Agent LLM call failed: {e}\n")
        return _finalize({
            "answer": f"I encountered an error while processing your request: {e}",
            "pending_events": [
                {"type": "error", "message": f"Agent error: {e}"}
            ],
        })

    try:
        parsed = parse_json_response(raw_response)
        if not isinstance(parsed, dict):
            parsed = {"final_answer": str(parsed), "sources": []}
    except (json.JSONDecodeError, ValueError, Exception) as e:
        sys.stderr.write(f"[agent] JSON parse failed: {e}\nRaw (first 300): {raw_response[:300]}\n")
        sys.stderr.flush()
        fallback = raw_response
        fa_match = re.search(r'"final_answer"\s*:\s*"', fallback)
        if fa_match:
            start = fa_match.end()
            depth = 0
            i = start
            while i < len(fallback):
                ch = fallback[i]
                if ch == '\\':
                    i += 2
                    continue
                if ch == '"' and depth == 0:
                    fallback = fallback[start:i]
                    break
                i += 1
            else:
                fallback = fallback[start:start + 4000]
            fallback = fallback.replace('\\"', '"').replace('\\n', '\n')
        parsed = {"final_answer": fallback, "sources": []}

    thinking = parsed.get("thinking", "")
    events: list[dict] = []

    if thinking:
        events.append({
            "type": "thinking",
            "step": f"Step {iteration + 1}",
            "reasoning": thinking,
        })

    ready_to_synth = parsed.get("ready_to_synthesize", False)
    if ready_to_synth and not force_answer_needs_tools(parsed):
        outline_hints = parsed.get("outline_hints", [])
        if not isinstance(outline_hints, list):
            outline_hints = []
        outline_hints = [h for h in outline_hints if isinstance(h, str) and h.strip()][:6]
        out: dict = {
            "outline_hints": outline_hints,
            "messages": [{
                "role": "assistant",
                "content": f"[handoff to synthesizer with {len(outline_hints)} outline hints]",
            }],
            "iteration": iteration + 1,
            "pending_events": events,
        }
        if classified_this_turn:
            out["query_type"] = query_type
            out["resolved_query"] = resolved_query
            out["requires_kb"] = requires_kb
        return _finalize(out)

    if "final_answer" in parsed and not force_answer_needs_tools(parsed):
        answer = parsed["final_answer"]
        sources = _merge_sources(answer, parsed.get("sources", []), state.get("sources", []))
        out = {
            "answer": answer,
            "sources": sources,
            "messages": [{
                "role": "assistant",
                "content": answer,
            }],
            "iteration": iteration + 1,
            "pending_events": events,
        }
        if classified_this_turn:
            out["query_type"] = query_type
            out["resolved_query"] = resolved_query
            out["requires_kb"] = requires_kb
        return _finalize(out)

    tool_calls = parsed.get("tool_calls", [])
    if not tool_calls:
        if state.get("retrieved_chunks") or state.get("web_results"):
            out = {
                "outline_hints": [],
                "messages": [{
                    "role": "assistant",
                    "content": "[fallback handoff to synthesizer]",
                }],
                "iteration": iteration + 1,
                "pending_events": events,
            }
            if classified_this_turn:
                out["query_type"] = query_type
                out["resolved_query"] = resolved_query
                out["requires_kb"] = requires_kb
            return _finalize(out)
        answer = parsed.get("final_answer", raw_response)
        sources = _merge_sources(answer, parsed.get("sources", []), state.get("sources", []))
        out = {
            "answer": answer,
            "sources": sources,
            "messages": [{"role": "assistant", "content": answer}],
            "iteration": iteration + 1,
            "pending_events": events,
        }
        if classified_this_turn:
            out["query_type"] = query_type
            out["resolved_query"] = resolved_query
            out["requires_kb"] = requires_kb
        return _finalize(out)

    _DETAIL_RE = re.compile(
        r'\b(more details?|detailed|in detail|details?|analysis|elaborate|in depth|deeper|expand on|tell me more|explain further|as much detail)\b',
        re.IGNORECASE,
    )
    is_detail_request = bool(_DETAIL_RE.search(query))
    if in_refinement:
        max_calls = MAX_REFINEMENT_TOOL_CALLS
    elif is_detail_request:
        max_calls = 10
    else:
        max_calls = 3
    if len(tool_calls) > max_calls:
        sys.stderr.write(
            f"[agent] capping tool_calls from {len(tool_calls)} to {max_calls} "
            f"(in_refinement={in_refinement})\n"
        )
        sys.stderr.flush()
        tool_calls = tool_calls[:max_calls]

    if not requires_kb and query_type in ("research", "simple_fact", "realtime"):
        before = len(tool_calls)
        tool_calls = [
            tc for tc in tool_calls
            if tc.get("tool", tc.get("tool_name", "")) not in (
                "knowledge_base_search", "document_deep_read", "batch_deep_read",
            )
        ]
        dropped = before - len(tool_calls)
        if dropped:
            sys.stderr.write(
                f"[agent] dropped {dropped} KB tool_call(s) because "
                f"requires_kb=False for query_type={query_type}\n"
            )
            sys.stderr.flush()

    formatted_calls = []
    for tc in tool_calls:
        call_id = str(uuid.uuid4())[:8]
        tool_name = tc.get("tool", tc.get("tool_name", "unknown"))
        tool_input = tc.get("input", tc.get("tool_input", {}))
        formatted_calls.append({
            "id": call_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
        })
        events.append({
            "type": "tool_call",
            "tool": tool_name,
            "input": tool_input,
            "id": call_id,
        })

    out = {
        "messages": [{
            "role": "agent_action",
            "tool_calls": formatted_calls,
        }],
        "iteration": iteration + 1,
        "pending_events": events,
    }
    if classified_this_turn:
        out["query_type"] = query_type
        out["resolved_query"] = resolved_query
        out["requires_kb"] = requires_kb
    return _finalize(out)


def force_answer_needs_tools(parsed: dict) -> bool:
    """Check if parsed response has both final_answer and tool_calls (prefer answer)."""
    return "tool_calls" in parsed and parsed.get("tool_calls")


def route_agent_output(state: DecipherAgentState) -> str:
    """Conditional edge: route to 'tools', 'synthesize', or 'answer'."""
    if state.get("answer"):
        return "answer"

    messages = state.get("messages", [])
    if messages:
        last = messages[-1]
        if isinstance(last, dict) and last.get("role") == "agent_action":
            return "tools"

    return "synthesize"
