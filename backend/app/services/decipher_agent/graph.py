"""
LangGraph StateGraph construction for the Decipher Agent.

Default (role-based) topology:

    prepare -> memory -> planner --{clarify}--> clarifier -> followups -> END
                                  \\--{agent}--> researcher (ReAct loop)
                                                  |
                                                  |-[tools]-> execute_tools -> researcher
                                                  |-[answer]-> verifier
                                                  \\-[synthesize]-> writer -> verifier

    verifier --{pass}--> followups
             --{re_plan}--> planner
             --{re_research}--> researcher
             --{re_write}--> writer

Each role can be individually rolled back to its legacy implementation via
env-var flag (see `_feature_flag`). Legacy path:

    prepare -> agent -> [tools -> agent]* -> synthesize -> critic -> followups
"""

from __future__ import annotations

import json
import os
import sys
import uuid

from langgraph.graph import StateGraph, END

from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.agent_node import agent_node, route_agent_output
from app.services.decipher_agent.tool_executor import tool_executor_node
from app.services.decipher_agent.synthesis import synthesize_node
from app.services.decipher_agent.critic import (
    run_research_critics,
    run_concise_critic,
)
from app.services.decipher_agent.memory import memory_node
from app.services.decipher_agent.planner import planner_node, route_planner
from app.services.decipher_agent.clarifier import clarifier_node
from app.services.decipher_agent.verifier import verifier_node, route_verifier
from app.services.decipher_agent.writer import writer_node
from app.services.decipher_agent.researcher import researcher_node, route_researcher
from app.services.decipher_agent.prompts import FOLLOWUP_PROMPT_TEMPLATE
from app.services.classification import detect_citation_exclusion
from app.services.history import manage_conversation_history
from app.services.file_processing import fetch_upload_from_s3
from app.services.llm import call_nova_pro, parse_json_response


def _feature_flag(name: str, default: str = "1") -> bool:
    """Return True if env var `name` is set to 1/true/on/yes (case-insensitive).

    Default is now "1" (on) — the role-based pipeline (Memory + Planner +
    Clarifier + Researcher + Writer + Verifier) is the production path.
    To roll back temporarily, set the corresponding env var to "0":

        DECIPHER_USE_NEW_PLANNER=0    # use legacy classifier path
        DECIPHER_USE_NEW_RESEARCHER=0 # use legacy agent_node (no coverage_matrix)
        DECIPHER_USE_NEW_WRITER=0     # use legacy synthesize_node
        DECIPHER_USE_NEW_VERIFIER=0   # use legacy critic_node

    Phase 5 surgical-rewriter (now default-on after smoke test showed the
    per-bullet path fires cleanly and monotonically reduces shallow_bullets
    across refinement cycles):

        DECIPHER_USE_SURGICAL_REWRITER=0  # fall back to full redraft on
                                          # rewrite_only cycles (kept as an
                                          # escape hatch; should not be
                                          # needed in production).
    """
    return (os.environ.get(name, default) or "").strip().lower() in (
        "1", "true", "on", "yes",
    )


USE_NEW_PLANNER = _feature_flag("DECIPHER_USE_NEW_PLANNER")
USE_NEW_VERIFIER = _feature_flag("DECIPHER_USE_NEW_VERIFIER")
USE_NEW_WRITER = _feature_flag("DECIPHER_USE_NEW_WRITER")
USE_NEW_RESEARCHER = _feature_flag("DECIPHER_USE_NEW_RESEARCHER")
USE_SURGICAL_REWRITER = _feature_flag("DECIPHER_USE_SURGICAL_REWRITER")

sys.stderr.write(
    f"[decipher.graph] feature flags: "
    f"new_planner={USE_NEW_PLANNER} "
    f"new_verifier={USE_NEW_VERIFIER} "
    f"new_writer={USE_NEW_WRITER} "
    f"new_researcher={USE_NEW_RESEARCHER} "
    f"surgical_rewriter={USE_SURGICAL_REWRITER}\n"
)
sys.stderr.flush()


def prepare_node(state: DecipherAgentState) -> dict:
    """Prepare context: hydrate uploads, manage history, detect prefs."""
    query = state.get("query", "")
    history = state.get("history", [])
    uploaded_files_raw = state.get("uploaded_files", [])

    exclude_citations, cleaned_query = detect_citation_exclusion(query, history)

    _, summary, full_history_text = manage_conversation_history(history)

    hydrated_files: list[dict] = []
    for uf in uploaded_files_raw:
        file_id = uf.get("id", uf.get("file_id", ""))
        user_id = uf.get("user_id", "anonymous")
        filename = uf.get("filename", "unknown")
        if file_id:
            data = fetch_upload_from_s3(user_id, file_id)
            if data:
                hydrated_files.append({
                    "file_id": file_id,
                    "user_id": user_id,
                    "filename": filename,
                    "text_preview": data.get("text_content", "")[:500],
                    "num_pages": data.get("num_pages", 0),
                })

    events = [{"type": "status", "message": "Analyzing your question..."}]

    turn_id = state.get("turn_id") or uuid.uuid4().hex

    return {
        "query": cleaned_query if cleaned_query != query else query,
        "history_summary": full_history_text,
        "uploaded_files": hydrated_files if hydrated_files else uploaded_files_raw,
        "exclude_citations": exclude_citations,
        "turn_id": turn_id,
        "iteration": 0,
        "messages": [],
        "retrieved_chunks": [],
        "sources": [],
        "web_results": [],
        "evidence": [],
        "deep_read_texts": {},
        "web_page_texts": {},
        "sub_questions": [],
        "outline_hints": [],
        "mapped_sources": [],
        "query_type": "",
        "resolved_query": "",
        "requires_kb": True,
        "conversation_memory": {},
        "intent_plan": {},
        "retrieval_plan": [],
        "coverage_matrix": {},
        "tool_policy": {},
        "fact_registry": [],
        "verification_report": {},
        "refinement_cycles": 0,
        "critic_issues": [],
        "critic_verdict": "",
        "critic_history": [],
        "pending_events": events,
    }


def followups_node(state: DecipherAgentState) -> dict:
    """Generate follow-up questions from the final answer."""
    answer = state.get("answer", "")
    query = state.get("query", "")
    uploaded_files = state.get("uploaded_files", []) or []

    if not answer or len(answer) < 50:
        return {"followup_questions": [], "pending_events": []}

    # When the user attached file(s) this turn, steer the follow-up
    # generator away from the generic international-development template
    # and toward questions that drill further into THIS document.
    upload_hint = ""
    if uploaded_files:
        names = [
            (uf.get("filename") or "").strip()
            for uf in uploaded_files
            if (uf.get("filename") or "").strip()
        ]
        if names:
            joined = ", ".join(names[:3])
            upload_hint = (
                f"\n\nNOTE: The user attached document(s) this turn: {joined}. "
                "Prefer follow-up questions that explore THIS document further "
                "(sections, key claims, specific numbers, action items, "
                "what's unclear in it) over generic international-development "
                "questions unrelated to the file."
            )

    answer_block = answer[:3000] + upload_hint
    prompt = (
        FOLLOWUP_PROMPT_TEMPLATE
        .replace("__QUERY__", query)
        .replace("__ANSWER__", answer_block)
    )
    try:
        raw = call_nova_pro(prompt, max_tokens=300, temperature=0.5)
        questions = parse_json_response(raw)
        if not isinstance(questions, list):
            questions = []
        questions = [q for q in questions if isinstance(q, str)][:3]
    except Exception as e:
        sys.stderr.write(f"Followup generation failed: {e}\n")
        questions = []

    return {
        "followup_questions": questions,
        "pending_events": [],
    }


MAX_REFINEMENT_CYCLES = 2


def critic_node(state: DecipherAgentState) -> dict:
    """Review the produced answer and decide whether to refine.

    Fail-open: any exception or unknown state defaults to verdict="pass" so
    the user always gets an answer.

    Budget: `MAX_REFINEMENT_CYCLES` refinement passes are allowed. Once the
    budget is exhausted, verdict is coerced to "pass" so the graph exits.
    """
    answer = state.get("answer", "") or ""
    query_type = state.get("query_type", "")
    cycles = int(state.get("refinement_cycles", 0) or 0)
    history = list(state.get("critic_history", []) or [])
    events: list[dict] = []

    if not answer or query_type == "conversational":
        return {
            "critic_verdict": "pass",
            "critic_issues": [],
            "critic_history": history,
            "pending_events": events,
        }

    if cycles >= MAX_REFINEMENT_CYCLES:
        sys.stderr.write(
            f"[critic] budget exhausted, forcing pass "
            f"(query_type={query_type} cycle={cycles}/{MAX_REFINEMENT_CYCLES})\n"
        )
        sys.stderr.flush()
        events.append({
            "type": "status",
            "message": "Refinement budget reached — finalizing answer.",
        })
        history.append({
            "cycle": cycles,
            "verdict": "pass",
            "reason": "budget_exhausted",
            "issues": [],
        })
        return {
            "critic_verdict": "pass",
            "critic_issues": [],
            "critic_history": history,
            "pending_events": events,
        }

    events.append({"type": "status", "message": "Reviewing answer quality..."})

    try:
        if query_type == "research":
            verdict = run_research_critics(
                query=state.get("query", ""),
                resolved_query=state.get("resolved_query", "") or "",
                answer=answer,
                sub_questions=state.get("sub_questions", []) or [],
                mapped_sources=state.get("mapped_sources", []) or [],
            )
        elif query_type in ("simple_fact", "realtime"):
            verdict = run_concise_critic(
                query=state.get("query", ""),
                resolved_query=state.get("resolved_query", "") or "",
                answer=answer,
                sources=state.get("sources", []) or [],
                web_page_texts=state.get("web_page_texts", {}) or {},
                query_type=query_type,
            )
        else:
            verdict = {"verdict": "pass", "issues": []}
    except Exception as e:
        sys.stderr.write(f"[critic] node failed, defaulting to pass: {e}\n")
        verdict = {"verdict": "pass", "issues": [], "reason": f"exception: {e}"}

    verdict_str = verdict.get("verdict", "pass")
    issues = verdict.get("issues", []) or []
    coverage = verdict.get("coverage_score", 10)
    accuracy = verdict.get("accuracy_score", 10)

    sys.stderr.write(
        f"[critic] query_type={query_type} verdict={verdict_str} "
        f"issues={len(issues)} cycle={cycles}/{MAX_REFINEMENT_CYCLES} "
        f"coverage={coverage} accuracy={accuracy}\n"
    )
    sys.stderr.flush()

    history.append({
        "cycle": cycles,
        "verdict": verdict_str,
        "issues": issues,
        "coverage_score": coverage,
        "accuracy_score": accuracy,
        "reason": verdict.get("reason", ""),
    })

    if verdict_str == "pass":
        events.append({"type": "status", "message": "Answer approved."})
        return {
            "critic_verdict": "pass",
            "critic_issues": [],
            "critic_history": history,
            "pending_events": events,
        }

    next_cycle = cycles + 1
    action_types = {i.get("type", "") for i in issues}
    needs_new_evidence = any(
        str(i.get("suggested_action", "")).startswith(("search_web:", "search_kb:"))
        for i in issues
    )
    msg = f"Found {len(issues)} issue(s), refining (cycle {next_cycle}/{MAX_REFINEMENT_CYCLES})"
    if needs_new_evidence:
        msg += " with targeted search."
    elif "wrong_classification" in action_types:
        msg += " — reclassifying query."
    else:
        msg += " — rewriting."
    events.append({"type": "status", "message": msg})

    return {
        "critic_verdict": "needs_refinement",
        "critic_issues": issues,
        "critic_history": history,
        "refinement_cycles": next_cycle,
        "pending_events": events,
    }


def route_critic(state: DecipherAgentState) -> str:
    """Conditional edge: decide where to go after the critic runs.

    - pass        -> followups (happy path / budget exhausted)
    - refine      -> agent (new retrieval or reclassification needed)
    - rewrite     -> synthesize (rewrite only, reuse existing evidence)
    """
    verdict = state.get("critic_verdict", "pass")
    if verdict != "needs_refinement":
        return "followups"

    issues = state.get("critic_issues", []) or []
    if not issues:
        return "followups"

    actions = [str(i.get("suggested_action", "")) for i in issues]
    needs_new_evidence = any(a.startswith(("search_web:", "search_kb:")) for a in actions)
    needs_reclassify = any(a.startswith("reclassify:") for a in actions)

    if needs_new_evidence or needs_reclassify:
        return "agent"

    query_type = state.get("query_type", "")
    if query_type == "research":
        return "synthesize"
    return "agent"


_compiled_graph = None


def build_agent_graph():
    """Construct and compile the Decipher Agent StateGraph.

    Topology depends on feature flags:

    - Default (flags off): ``prepare -> agent -> ...`` (legacy ReAct).
    - ``DECIPHER_USE_NEW_PLANNER=1``: ``prepare -> memory -> planner ->
      {clarifier | agent} -> ...``. The Planner writes the legacy
      (query_type, resolved_query, requires_kb) fields on state so the
      existing agent_node / synthesis stay compatible.
    """
    graph = StateGraph(DecipherAgentState)

    graph.add_node("prepare", prepare_node)
    agent_impl = researcher_node if USE_NEW_RESEARCHER else agent_node
    agent_route = route_researcher if USE_NEW_RESEARCHER else route_agent_output
    graph.add_node("agent", agent_impl)
    graph.add_node("execute_tools", tool_executor_node)
    if USE_NEW_RESEARCHER:
        sys.stderr.write(
            "[graph] DECIPHER_USE_NEW_RESEARCHER=1 — agent node wraps "
            "researcher (coverage_matrix + adaptive tool policy)\n"
        )
        sys.stderr.flush()
    synthesize_impl = writer_node if USE_NEW_WRITER else synthesize_node
    graph.add_node("synthesize", synthesize_impl)
    if USE_NEW_WRITER:
        sys.stderr.write(
            "[graph] DECIPHER_USE_NEW_WRITER=1 — synthesize node uses writer_node "
            "(fact_registry + memory-aware draft)\n"
        )
        sys.stderr.flush()
    review_node_name = "verifier" if USE_NEW_VERIFIER else "critic"
    graph.add_node(review_node_name, verifier_node if USE_NEW_VERIFIER else critic_node)
    graph.add_node("followups", followups_node)

    if USE_NEW_PLANNER:
        graph.add_node("memory", memory_node)
        graph.add_node("planner", planner_node)
        graph.add_node("clarifier", clarifier_node)

    graph.set_entry_point("prepare")

    if USE_NEW_PLANNER:
        graph.add_edge("prepare", "memory")
        graph.add_edge("memory", "planner")
        graph.add_conditional_edges("planner", route_planner, {
            "clarify": "clarifier",
            "agent": "agent",
        })
        graph.add_edge("clarifier", "followups")
        sys.stderr.write(
            "[graph] DECIPHER_USE_NEW_PLANNER=1 — "
            "prepare -> memory -> planner -> {clarifier | agent}\n"
        )
        sys.stderr.flush()
    else:
        graph.add_edge("prepare", "agent")

    graph.add_conditional_edges("agent", agent_route, {
        "tools": "execute_tools",
        "synthesize": "synthesize",
        "answer": review_node_name,
    })

    graph.add_edge("execute_tools", "agent")
    graph.add_edge("synthesize", review_node_name)

    if USE_NEW_VERIFIER:
        re_plan_target = "planner" if USE_NEW_PLANNER else "agent"
        graph.add_conditional_edges("verifier", route_verifier, {
            "followups": "followups",
            "re_plan": re_plan_target,
            "re_research": "agent",
            "re_write": "synthesize",
        })
        sys.stderr.write(
            "[graph] DECIPHER_USE_NEW_VERIFIER=1 — verifier routes "
            f"{{re_plan->{re_plan_target}, re_research->agent, re_write->synthesize}}\n"
        )
        sys.stderr.flush()
    else:
        graph.add_conditional_edges("critic", route_critic, {
            "followups": "followups",
            "agent": "agent",
            "synthesize": "synthesize",
        })

    graph.add_edge("followups", END)

    return graph.compile()


def get_compiled_graph():
    """Singleton access to the compiled graph."""
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_agent_graph()
    return _compiled_graph
