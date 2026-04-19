"""
Clarifier node for the Decipher Agent — Phase 1 of the role-based redesign.

Fires ONLY when the Planner emitted `intent_plan.needs_clarification=true`
(or `intent=clarify`). Produces a short assistant reply that presents the
2-3 candidate interpretations and asks the user to pick one.

Never runs retrieval. Never hands off to the synthesizer. This is a
deliberate one-turn handshake: the user types a reply, the next turn
starts fresh with the Planner, and the Planner will now have enough
context to pick a confident intent.

Output contract (matches what the rest of the graph expects after a
research answer):
  - `answer` — markdown string with a brief framing sentence + a
    numbered list of candidate interpretations + a "reply with 1/2/3"
    footer.
  - `sources` — empty list (clarifier never cites sources).
  - `followup_questions` — the clarification candidates themselves,
    so the UI can render them as clickable buttons.
"""

from __future__ import annotations

import sys
from typing import Any


def _format_clarification_answer(
    query: str,
    candidates: list[dict],
    prior_topic: str = "",
) -> str:
    """Build the short markdown body shown to the user."""
    if not candidates:
        return (
            "Could you share a bit more context about what you'd like me to focus on? "
            "Your message is a little ambiguous given the conversation so far."
        )

    prior_phrase = ""
    if prior_topic:
        prior_phrase = (
            f" The most recent discussion touched on **{prior_topic}**, but "
            f'"{query}" could plausibly mean a few different things.'
        )

    lines = [
        "Could you clarify which direction you'd like me to take?"
        + prior_phrase,
        "",
        "**Possible interpretations:**",
    ]
    for i, cand in enumerate(candidates, start=1):
        label = (cand.get("label") or f"Option {i}").strip()
        question = (cand.get("question") or "").strip()
        if label and label.lower() != f"option {i}":
            lines.append(f"{i}. **{label}** — {question}")
        else:
            lines.append(f"{i}. {question}")
    lines.extend([
        "",
        "Reply with the number (or a short phrase) and I'll dive in.",
    ])
    return "\n".join(lines)


def clarifier_node(state: Any) -> dict:
    """LangGraph node. Builds the clarification reply from
    `intent_plan.clarification_candidates` and writes it to
    `state.answer`, short-circuiting the rest of the pipeline.
    """
    plan = state.get("intent_plan", {}) or {}
    query = state.get("query", "") or ""
    memory = state.get("conversation_memory", {}) or {}

    candidates = plan.get("clarification_candidates") or []
    recent_topics = memory.get("recent_topics") or []
    prior_topic = recent_topics[-1] if recent_topics else (memory.get("main_domain") or "")

    answer = _format_clarification_answer(
        query=query,
        candidates=candidates,
        prior_topic=str(prior_topic or ""),
    )

    followup_questions: list[str] = []
    for cand in candidates[:3]:
        q = (cand.get("question") or "").strip()
        if q:
            followup_questions.append(q)

    sys.stderr.write(
        f'[clarifier] query="{query[:80]}" '
        f'candidates={len(candidates)} '
        f'prior_topic="{prior_topic[:60]}"\n'
    )
    sys.stderr.flush()

    events = [{
        "type": "status",
        "message": "Asked a clarifying question — no retrieval run.",
    }]

    return {
        "answer": answer,
        "sources": [],
        "mapped_sources": [],
        "sub_questions": [],
        "followup_questions": followup_questions,
        "critic_issues": [],
        "critic_verdict": "pass",
        "pending_events": events,
        "messages": [{
            "role": "assistant",
            "content": answer,
        }],
    }
