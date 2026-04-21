"""
State definition for the Decipher Agent LangGraph pipeline.
"""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict


def replace_value(existing, new):
    """Reducer that overwrites with the latest value."""
    return new


class ToolCallRecord(TypedDict, total=False):
    id: str
    tool_name: str
    tool_input: dict
    tool_output: str
    summary: str
    duration_ms: int
    # Best-effort token / cost accounting populated by the tool executor.
    # For tools that invoke Nova internally (document_deep_read,
    # web_page_read, upload_analyzer, theory_of_change, intervention_finder,
    # evidence_extractor, batch_document_analysis) this is an estimate
    # derived from output text size + a constant input multiplier; for
    # pure-retrieval tools (knowledge_base_search, web_search) cost_usd
    # is 0 and the token_* fields are sized for the prompt-trimmer.
    token_in: int
    token_out: int
    cost_usd: float


class DecipherAgentState(TypedDict, total=False):
    # --- Inputs (set once in prepare) ---
    query: str
    history: list[dict]
    uploaded_files: list[dict]
    history_summary: str
    exclude_citations: bool
    # Unique id for this turn. Stamped once in `prepare_node`. Used by
    # `tool_runner` to key the per-turn cache so cross-iteration tool-call
    # dedup is strict (never bleeds across concurrent turns/users).
    turn_id: Annotated[str, replace_value]

    # --- Agent loop ---
    messages: Annotated[list[dict], operator.add]
    tool_calls_log: Annotated[list[ToolCallRecord], operator.add]
    iteration: Annotated[int, replace_value]

    # --- Accumulated context from tools ---
    retrieved_chunks: Annotated[list[dict], replace_value]
    sources: Annotated[list[dict], replace_value]
    web_results: Annotated[list[dict], replace_value]
    evidence: Annotated[list[dict], replace_value]
    deep_read_texts: Annotated[dict, replace_value]
    web_page_texts: Annotated[dict, replace_value]

    # --- Query classification (set once at start) ---
    query_type: Annotated[str, replace_value]
    # Self-contained, context-expanded version of `query` used for tool calls
    # and synthesis prompts. Equals `query` when no follow-up resolution is
    # needed; empty string for pure conversational greetings.
    resolved_query: Annotated[str, replace_value]
    # True when the USAID development KB is likely to contain relevant
    # material for this query. When False, agent skips knowledge_base_search.
    requires_kb: Annotated[bool, replace_value]

    # --- Phase 1: Memory + Planner + Clarifier (new role-based pipeline) ---
    # Extracted conversation-level facts the Planner and Verifier both read
    # so they can reason about scope-reset / novelty across turns.
    # Shape: {first_research_question, recent_topics, prior_answer_summary,
    #         open_scope_stack, cited_sources_summary}
    conversation_memory: Annotated[dict, replace_value]
    # Typed IntentPlan emitted by the Planner. Shape:
    # {intent: "conversational|simple_fact|realtime|research|clarify",
    #  scope_signal: "reset|broaden|narrow|continue|fresh",
    #  resolved_query: str,
    #  needs_clarification: bool,
    #  clarification_candidates: [{label, question}],
    #  retrieval_plan: [{sub_question, rationale, preferred_tools, must_cover}],
    #  requires_kb: bool,
    #  answer_style: "concise|deep_research|clarify_only",
    #  reason: str}
    intent_plan: Annotated[dict, replace_value]
    # Per-sub-question retrieval plan carried forward by the Researcher
    # (Phase 4). Mirrors intent_plan.retrieval_plan but is kept separately
    # so refinement cycles can mutate it without losing the original.
    retrieval_plan: Annotated[list[dict], replace_value]
    # {sub_question_text: [source_id, ...]} coverage accounting (Phase 4).
    coverage_matrix: Annotated[dict, replace_value]
    # Advisory tool policy emitted by the Researcher (Phase 4b). Shape:
    # {preferred: [...], allowed: [...], blocked: [...]}.
    tool_policy: Annotated[dict, replace_value]
    # Canonical facts clustered from mapped_sources by the Writer (Phase 3).
    fact_registry: Annotated[list[dict], replace_value]
    # Structured verifier output (Phase 2). Shape:
    # {per_dimension: {name: {verdict, score, issues}}, suggested_route,
    #  summary_reason}
    verification_report: Annotated[dict, replace_value]

    # --- Synthesis outputs ---
    sub_questions: Annotated[list[str], replace_value]
    outline_hints: Annotated[list[str], replace_value]
    mapped_sources: Annotated[list[dict], replace_value]

    # --- Critic / refinement loop ---
    # Number of refinement cycles consumed so far (hard cap enforced in graph).
    refinement_cycles: Annotated[int, replace_value]
    # Most recent critic issues (structured) — consumed by agent_node /
    # synthesize_node when non-empty to drive targeted revisions.
    critic_issues: Annotated[list[dict], replace_value]
    # Latest critic verdict: "pass" | "needs_refinement" | "" (not yet run).
    critic_verdict: Annotated[str, replace_value]
    # Append-only log of every critic pass for observability / SSE.
    critic_history: Annotated[list[dict], replace_value]

    # --- Final output ---
    answer: Annotated[str, replace_value]
    followup_questions: Annotated[list[str], replace_value]

    # --- SSE event queue (drained by stream.py after each node) ---
    pending_events: Annotated[list[dict], operator.add]
