"""
Researcher node — Phase 4 of the role-based redesign.

Wraps the existing `agent_node` ReAct loop with two new behaviors:

  1. **Coverage tracking.** Before and after every agent turn, compute a
     `coverage_matrix` keyed by the Planner's `retrieval_plan`
     sub-questions. Each row tracks which tools have been tried for that
     sub-question and how many pieces of evidence we've accumulated. The
     verifier and downstream writer both read this matrix.

  2. **Adaptive tool selection hints.** Expose helper policies
     (`tool_policy_for_intent`) that constrain which tools should fire
     per turn based on intent:
         - realtime                  -> web_search + web_page_read only
         - research with requires_kb -> KB first, web gap-fill
         - research, kb_not_required -> web only
         - simple_fact               -> web only
     These hints are written to state so the Phase 4b prompt-level
     enforcement can read them and so downstream tool execution can
     prune irrelevant tool calls without breaking the ReAct loop.

Routing remains the same as `agent_node`: researcher returns one of
"tools" / "synthesize" / "answer". If the agent decided to synthesize
but the coverage matrix shows a sub-question with zero evidence AND we
have iteration budget remaining AND the retrieval_plan said that
sub-question is required, we override the routing to "tools" once to
force a targeted search.

The researcher NEVER overrides routing more than once per turn — the
LLM's judgment is respected after the first nudge.
"""

from __future__ import annotations

import sys

from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.agent_node import (
    agent_node,
    route_agent_output,
    MAX_ITERATIONS as _AGENT_MAX_ITERATIONS,
)


# Keep the researcher's iteration budget aligned with the agent's forced-
# handoff limit. The nudge-back-to-tools override checks
# `iteration >= MAX_ITERATIONS - 1`, so at most ONE nudge can fire before
# the agent's own forced handoff. Previously this was hardcoded to 8 while
# the agent was 5 — meaning the nudge could fire at an iteration that the
# agent had already force-handed-off at, wasting a graph turn.
MAX_ITERATIONS = _AGENT_MAX_ITERATIONS


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def _keyword_tokens(text: str) -> set[str]:
    """Small bag of content words for keyword matching between a
    sub-question and retrieved chunks / web results. Coarse on purpose —
    we only use it to tell "has any evidence at all" from "no evidence"."""
    import re
    return {
        tok
        for tok in re.findall(r"[a-zA-Z][a-zA-Z0-9\-]{3,}", (text or "").lower())
        if len(tok) > 4
    } - {
        "about", "which", "where", "these", "their", "there", "should",
        "would", "could", "every", "other", "those", "after", "before",
    }


def _evidence_for_subquestion(
    sub_question: str,
    retrieved_chunks: list[dict],
    web_results: list[dict],
    web_page_texts: dict,
    deep_read_texts: dict,
) -> dict:
    """Return a lightweight coverage tally for one sub-question:
    {kb_hits, web_hits, deep_hits, tokens_overlap}.

    Token overlap is the number of content-word tokens from the
    sub-question that appear in ANY retrieved chunk/snippet. It's a
    coarse "is there any signal" metric, not a quality score.
    """
    q_tokens = _keyword_tokens(sub_question)
    if not q_tokens:
        return {"kb_hits": 0, "web_hits": 0, "deep_hits": 0, "overlap": 0}

    kb_hits = 0
    for c in retrieved_chunks:
        text = (
            (c.get("chunk_text") or "")
            + " " + (c.get("text_preview") or "")
            + " " + (c.get("doc_title") or "")
        )
        if q_tokens & _keyword_tokens(text):
            kb_hits += 1

    web_hits = 0
    for r in web_results:
        blob = (r.get("title") or "") + " " + (r.get("snippet") or "")
        page_text = (web_page_texts or {}).get(r.get("url", ""), "")
        if q_tokens & (_keyword_tokens(blob) | _keyword_tokens(page_text[:2000])):
            web_hits += 1

    deep_hits = sum(
        1 for txt in (deep_read_texts or {}).values()
        if q_tokens & _keyword_tokens((txt or "")[:3000])
    )

    overlap = len(q_tokens & _keyword_tokens(
        " ".join(
            (c.get("chunk_text") or "")[:300] for c in retrieved_chunks[:5]
        ) + " " + " ".join(
            (r.get("snippet") or "") for r in web_results[:10]
        )
    ))

    return {
        "kb_hits": kb_hits,
        "web_hits": web_hits,
        "deep_hits": deep_hits,
        "overlap": overlap,
    }


def _compute_coverage_matrix(
    retrieval_plan: list[dict],
    sub_questions_fallback: list[str],
    retrieved_chunks: list[dict],
    web_results: list[dict],
    web_page_texts: dict,
    deep_read_texts: dict,
    mapped_sources: list[dict],
) -> dict:
    """Build the coverage_matrix keyed by sub-question.

    Output shape:
      {
        "rows": [
          {
            "sub_question":   str,
            "required":       bool,
            "tools_planned":  list[str],
            "kb_hits":        int,
            "web_hits":       int,
            "deep_hits":      int,
            "mapped":         int,       # count of mapped_sources that
                                          # plausibly covered this sub-q
            "sufficient":     bool,
            "reason":         str,
          },
          ...
        ],
        "sufficient_overall": bool,
        "gaps":               list[str],   # sub-questions with zero evidence
      }
    """
    rows: list[dict] = []
    source_items: list[tuple[str, list[str]]] = []

    if retrieval_plan:
        for item in retrieval_plan:
            sq = (item.get("sub_question") or "").strip()
            if not sq:
                continue
            required = bool(item.get("required", True))
            tools = item.get("tools") or []
            if not isinstance(tools, list):
                tools = []
            source_items.append((sq, tools))
            rows.append({
                "sub_question": sq,
                "required": required,
                "tools_planned": [str(t) for t in tools],
            })
    else:
        for sq in sub_questions_fallback:
            sq = (sq or "").strip()
            if not sq:
                continue
            source_items.append((sq, []))
            rows.append({
                "sub_question": sq,
                "required": True,
                "tools_planned": [],
            })

    mapped_blob_tokens = [
        _keyword_tokens(
            (m.get("title") or "") + " " + (m.get("evidence") or "")
            + " " + " ".join(m.get("key_findings") or [])
        )
        for m in mapped_sources
    ]

    gaps: list[str] = []
    any_insufficient = False

    for row in rows:
        sq = row["sub_question"]
        ev = _evidence_for_subquestion(
            sq, retrieved_chunks, web_results, web_page_texts, deep_read_texts,
        )
        q_tokens = _keyword_tokens(sq)
        mapped_count = sum(1 for mtok in mapped_blob_tokens if q_tokens & mtok)

        total_hits = ev["kb_hits"] + ev["web_hits"] + ev["deep_hits"]
        # A single deep-read or uploaded-file analysis is high-signal
        # evidence — it's a full-document summary, not a snippet. Treat
        # `deep_hits >= 1` as sufficient on its own so upload-anchored
        # sub-questions don't trigger the "needs more evidence" nudge
        # loop when upload_analyzer has already produced an analysis.
        sufficient = (
            mapped_count >= 1
            or ev["deep_hits"] >= 1
            or total_hits >= 2
            or (total_hits >= 1 and ev["overlap"] >= 2)
        )

        reason_parts = []
        if mapped_count:
            reason_parts.append(f"mapped={mapped_count}")
        if total_hits:
            reason_parts.append(f"hits={total_hits}")
        if ev["overlap"]:
            reason_parts.append(f"overlap={ev['overlap']}")
        reason = ", ".join(reason_parts) or "no signal"

        row.update({
            "kb_hits": ev["kb_hits"],
            "web_hits": ev["web_hits"],
            "deep_hits": ev["deep_hits"],
            "mapped": mapped_count,
            "sufficient": sufficient,
            "reason": reason,
        })

        if not sufficient and row.get("required", True):
            gaps.append(sq)
            any_insufficient = True

    return {
        "rows": rows,
        "sufficient_overall": (not any_insufficient) if rows else True,
        "gaps": gaps,
    }


def tool_policy_for_intent(intent_plan: dict, query_type: str) -> dict:
    """Return a dict describing which tools SHOULD fire based on intent.

    Shape: {"preferred": [...], "allowed": [...], "blocked": [...]}.
    Callers can use this to nudge the ReAct prompt or filter
    speculative tool calls. This is advisory — the LLM still picks
    tools; we just prefer/drop at the edges.
    """
    effective_intent = ""
    if intent_plan:
        effective_intent = str(intent_plan.get("intent", "")).strip().lower()
    qt = (query_type or "").strip().lower()

    # Upload-primary: user attached a file and asked a short imperative.
    # The attached document IS the anchor source. KB/web are available
    # as AUXILIARY context — they're only blocked for the shallow
    # "concise" depth (e.g. bare "explain" on a fresh upload), where
    # filename collisions would pollute citations. For "detailed" or
    # in-domain uploads, all tools are allowed so the writer can enrich
    # the answer with outside context.
    if (intent_plan or {}).get("upload_primary"):
        in_domain = bool(intent_plan.get("upload_in_domain"))
        if in_domain:
            return {
                "preferred": ["upload_analyzer",
                              "knowledge_base_search", "web_search"],
                "allowed":   ["upload_analyzer",
                              "knowledge_base_search", "document_deep_read",
                              "web_search", "web_page_read"],
                "blocked":   [],
            }
        # Off-domain (any depth): web_search is PREFERRED alongside
        # upload_analyzer so the agent enriches off-domain summaries
        # with external context. KB stays blocked at all depths — KB
        # hits on off-domain topics just bloat the answer with
        # irrelevant citations and would trip the rigid research-writer
        # scaffolding. Depth is handled by the writer, not by toggling
        # KB on/off.
        return {
            "preferred": ["upload_analyzer", "web_search"],
            "allowed":   ["upload_analyzer", "web_search", "web_page_read"],
            "blocked":   ["knowledge_base_search"],
        }

    if effective_intent == "realtime" or qt == "realtime":
        return {
            "preferred": ["web_search", "web_page_read"],
            "allowed":   ["web_search", "web_page_read"],
            "blocked":   ["knowledge_base_search", "document_deep_read"],
        }

    if effective_intent == "simple_fact" or qt == "simple_fact":
        return {
            "preferred": ["web_search", "web_page_read"],
            "allowed":   ["web_search", "web_page_read", "knowledge_base_search"],
            "blocked":   [],
        }

    requires_kb = bool(
        (intent_plan or {}).get("requires_kb", True)
    )

    if requires_kb:
        pref = ["knowledge_base_search", "document_deep_read", "web_search"]
        allow = ["knowledge_base_search", "document_deep_read",
                 "web_search", "web_page_read"]
        # Recommendation pivot: surface intervention_finder as a first-class
        # specialist tool when the planner asked for project-grounded
        # recommendations. We insert at the front of `preferred` so the
        # ReAct agent prompts the model to consider it on the first turn.
        # See agent_node first-turn block — the 3-call mandate also fires
        # off `answer_style`, so policy and prompt stay consistent.
        style = (intent_plan or {}).get("answer_style", "")
        if isinstance(style, str) and style.strip().lower() == "recommendation":
            pref.insert(0, "intervention_finder")
            allow.insert(0, "intervention_finder")
        return {
            "preferred": pref,
            "allowed":   allow,
            "blocked":   [],
        }

    return {
        "preferred": ["web_search", "web_page_read"],
        "allowed":   ["web_search", "web_page_read", "knowledge_base_search"],
        "blocked":   [],
    }


def _update_or_inherit(state_update: dict, state: DecipherAgentState, key: str):
    if key in state_update:
        return state_update[key]
    return state.get(key)


def researcher_node(state: DecipherAgentState) -> dict:
    """Delegate the ReAct decision to `agent_node`, then compute/update
    `coverage_matrix` and `tool_policy` on the returned state dict.

    This wrapper is safe behind `DECIPHER_USE_NEW_RESEARCHER`: with the
    flag off, the graph uses `agent_node` directly and skips the
    coverage bookkeeping entirely.
    """
    result = agent_node(state)
    if not isinstance(result, dict):
        return result

    retrieval_plan = (
        _update_or_inherit(result, state, "retrieval_plan") or []
    )
    sub_questions_fallback = (
        _update_or_inherit(result, state, "sub_questions") or []
    )
    retrieved_chunks = _update_or_inherit(result, state, "retrieved_chunks") or []
    web_results = _update_or_inherit(result, state, "web_results") or []
    web_page_texts = _update_or_inherit(result, state, "web_page_texts") or {}
    deep_read_texts = _update_or_inherit(result, state, "deep_read_texts") or {}
    mapped_sources = _update_or_inherit(result, state, "mapped_sources") or []
    intent_plan = _update_or_inherit(result, state, "intent_plan") or {}
    query_type = _update_or_inherit(result, state, "query_type") or ""

    matrix = _compute_coverage_matrix(
        retrieval_plan=retrieval_plan,
        sub_questions_fallback=sub_questions_fallback,
        retrieved_chunks=retrieved_chunks,
        web_results=web_results,
        web_page_texts=web_page_texts,
        deep_read_texts=deep_read_texts,
        mapped_sources=mapped_sources,
    )
    # Preserve the nudge count across iterations. Without this the flag
    # lives on the old matrix dict which we overwrite here, so `route_researcher`
    # happily nudges again every turn and pegs the graph at the recursion
    # limit. We cap at ONE nudge per turn regardless.
    prior_matrix = state.get("coverage_matrix", {}) or {}
    if prior_matrix.get("nudged"):
        matrix["nudged"] = True
    policy = tool_policy_for_intent(intent_plan, query_type)

    iteration = int(_update_or_inherit(result, state, "iteration") or 0)
    gaps = matrix.get("gaps", []) or []
    sys.stderr.write(
        f"[researcher] iter={iteration}/{MAX_ITERATIONS} rows={len(matrix.get('rows', []))} "
        f"sufficient={matrix.get('sufficient_overall')} gaps={len(gaps)} "
        f"policy_preferred={policy.get('preferred')}\n"
    )
    sys.stderr.flush()

    result["coverage_matrix"] = matrix
    result["tool_policy"] = policy
    return result


def route_researcher(state: DecipherAgentState) -> str:
    """Conditional edge after the researcher. Starts from the same
    decision as `route_agent_output`, but overrides ONCE per turn:

    - If the agent decided to synthesize, but the coverage_matrix has
      required gaps, AND we still have iteration budget, AND we have
      not already nudged this turn, return "tools" to force one more
      targeted retrieval pass.

    - The nudge is recorded on `state.coverage_matrix["nudged"]` so we
      never nudge twice in a row (the writer/verifier still have the
      refinement loop as a safety net).
    """
    base = route_agent_output(state)
    if base != "synthesize":
        return base

    matrix = state.get("coverage_matrix", {}) or {}
    gaps = matrix.get("gaps", []) or []
    if not gaps:
        return base

    iteration = int(state.get("iteration", 0) or 0)
    if iteration >= MAX_ITERATIONS - 1:
        return base

    if matrix.get("nudged"):
        return base

    matrix["nudged"] = True
    state["coverage_matrix"] = matrix
    sys.stderr.write(
        f"[researcher.route] nudging back to tools — "
        f"gaps={len(gaps)} iter={iteration}\n"
    )
    sys.stderr.flush()
    return "tools"
