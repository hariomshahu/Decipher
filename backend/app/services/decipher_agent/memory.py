"""
Conversation memory extractor for the Decipher Agent.

Runs ONCE per turn, right after `prepare_node`. Produces a structured
`conversation_memory` dict that the Planner (Phase 1) and Verifier
(Phase 2) both read so the agent can reason about:

- **First research question of the session** — so scope-reset follow-ups
  ("make a proposal of all interventions") can snap back to the original
  broad topic instead of inheriting the last narrow subtopic.
- **Recent topics** — compact list of the last 2-3 narrow sub-topics the
  conversation has drilled into.
- **Prior answer summary** — what the last assistant turn actually said,
  so the Writer can avoid restating it and the Verifier can run a novelty
  check.
- **Open scope stack** — a cheap heuristic list of topics that were
  introduced but not yet fully resolved, letting the Planner resolve
  pronouns / "tell me more" robustly.
- **Cited sources summary** — title/s3_key/url of sources cited in the
  last answer, so follow-ups referencing `[N]` still resolve correctly.

Fails open: on any exception, returns a minimally populated dict rather
than blocking the pipeline. Heuristics handle the common cases
(first turn, conversational-only history) without ever hitting Nova.
"""

from __future__ import annotations

import re
import sys
import time
from typing import Any

from app.services.llm import call_nova_pro, parse_json_response


_GREETING_RE = re.compile(
    r"^\s*(hi+|hey+|hello+|yo+|sup|howdy|thanks|thank\s+you|thx|ok|okay|"
    r"cool|nice|gm|gn|bye|good\s+(morning|afternoon|evening|night))\b"
    r"[\s!.?]*$",
    re.IGNORECASE,
)


def _is_substantive_user_turn(text: str) -> bool:
    """A substantive user turn is anything that isn't a greeting/thanks/ack.

    Used to pick out the 'first research question' of the session.
    """
    if not text or len(text.strip()) < 4:
        return False
    if _GREETING_RE.match(text.strip()):
        return False
    return True


def _pick_first_research_question(history: list[dict]) -> str:
    """Walk the history from oldest to newest and return the first user
    message that looks substantive. Falls back to empty string.
    """
    for msg in history:
        if msg.get("role") != "user":
            continue
        content = str(msg.get("content", "") or "")
        if _is_substantive_user_turn(content):
            return content.strip()[:600]
    return ""


def _last_assistant_answer(history: list[dict]) -> dict:
    """Return the MOST RECENT assistant turn (content + cited sources) as
    a dict `{content, sources}`. Empty dict if none exists.
    """
    for msg in reversed(history):
        if msg.get("role") != "assistant":
            continue
        content = str(msg.get("content", "") or "")
        sources = msg.get("sources") or []
        return {"content": content, "sources": sources}
    return {}


def _cited_sources_compact(sources: list[dict], limit: int = 12) -> list[dict]:
    """Keep id / title / (s3_key or url) only, so the memory object stays
    small when it gets logged or serialized.
    """
    compact: list[dict] = []
    for s in (sources or [])[:limit]:
        entry: dict = {
            "id": str(s.get("id", "") or ""),
            "title": str(s.get("title", "") or s.get("doc_title", "") or "")[:160],
        }
        if s.get("s3_key"):
            entry["s3_key"] = str(s.get("s3_key", ""))
        elif s.get("url"):
            entry["url"] = str(s.get("url", ""))
        compact.append(entry)
    return compact


def _history_as_text(history: list[dict], max_chars: int = 6000) -> str:
    """Flatten history into a compact text block for the LLM. Unlike the
    history_summary used by the classifier, we keep the FULL user messages
    (since those drive scope decisions) and truncate assistant replies to
    ~300 chars each.
    """
    lines: list[str] = []
    for msg in history:
        role = str(msg.get("role", "") or "user").upper()
        content = str(msg.get("content", "") or "")
        if role == "ASSISTANT":
            content = content[:350] + ("..." if len(content) > 350 else "")
        else:
            content = content[:600]
        if not content.strip():
            continue
        lines.append(f"{role}: {content}")
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[-max_chars:]
    return text


_MEMORY_PROMPT = """You are the Memory extractor for a multi-turn RAG agent.

Read the conversation below and produce a compact structured "conversation memory" the planner will use on the NEXT user turn. Your job is to identify:

1. `first_research_question` — the FIRST substantive (non-greeting) user question of this session, verbatim or near-verbatim. Greetings ("hi", "thanks") do not count.
2. `recent_topics` — up to 3 narrow topics the conversation has drilled into recently, in order (most recent last). Each topic is 2-6 words.
3. `prior_answer_summary` — 2-3 sentence summary of what the MOST RECENT assistant turn said (focus on the core claim + the main entity/program/number named). If the last assistant turn was a greeting, set this to empty string.
4. `open_scope_stack` — topics that were introduced but not yet fully resolved (e.g. a broad question was asked, then the conversation narrowed into a sub-topic — the broader topic is still "open"). Most recent first. Empty list if nothing is open.
5. `main_domain` — one-line domain label ("weather in Chicago", "NVIDIA stock", "malnutrition interventions under 5", "Apple stock", etc.). Used by the Planner to sanity-check scope signals.

Conversation:
---
{history_text}
---

Return ONLY valid JSON with this exact shape:
{{
  "first_research_question": "...",
  "recent_topics": ["...", "..."],
  "prior_answer_summary": "...",
  "open_scope_stack": ["...", "..."],
  "main_domain": "..."
}}"""


def _default_memory(
    first_research_question: str,
    prior_answer: dict,
) -> dict:
    """Fallback memory object when we skip the LLM call or it fails."""
    prior_summary = ""
    prior_content = str(prior_answer.get("content", "") or "")
    if prior_content:
        prior_summary = prior_content[:400].replace("\n", " ").strip()
    return {
        "first_research_question": first_research_question,
        "recent_topics": [],
        "prior_answer_summary": prior_summary,
        "open_scope_stack": [first_research_question] if first_research_question else [],
        "main_domain": "",
        "cited_sources_summary": _cited_sources_compact(prior_answer.get("sources") or []),
    }


def extract_conversation_memory(history: list[dict]) -> dict:
    """Return a `conversation_memory` dict for the current turn.

    Inputs:
      - `history` is the raw list of {role, content, sources?} messages
        representing prior turns (NOT including the current user turn —
        LangGraph passes that as `query` separately).

    Output shape:
      {
        "first_research_question": str,
        "recent_topics": [str, ...],
        "prior_answer_summary": str,
        "open_scope_stack": [str, ...],
        "main_domain": str,
        "cited_sources_summary": [{id, title, s3_key|url}, ...],
      }

    Skips the LLM call entirely when history is empty or only contains
    greetings, since the structured output is trivially derivable.
    """
    t0 = time.time()

    if not history:
        return {
            "first_research_question": "",
            "recent_topics": [],
            "prior_answer_summary": "",
            "open_scope_stack": [],
            "main_domain": "",
            "cited_sources_summary": [],
        }

    first_q = _pick_first_research_question(history)
    prior_answer = _last_assistant_answer(history)

    substantive_user_count = sum(
        1 for m in history
        if m.get("role") == "user" and _is_substantive_user_turn(str(m.get("content", "") or ""))
    )
    if substantive_user_count <= 1 and not prior_answer.get("content"):
        sys.stderr.write(
            "[memory] single-turn / greeting-only history — skipping Nova call\n"
        )
        sys.stderr.flush()
        return _default_memory(first_q, prior_answer)

    history_text = _history_as_text(history)
    if not history_text.strip():
        return _default_memory(first_q, prior_answer)

    prompt = _MEMORY_PROMPT.format(history_text=history_text)

    try:
        raw = call_nova_pro(
            prompt,
            system_prompt=(
                "You extract compact conversation-memory objects for a "
                "multi-turn research agent. Return valid JSON only."
            ),
            max_tokens=500,
            temperature=0.0,
        )
        parsed = parse_json_response(raw) or {}
        if not isinstance(parsed, dict):
            raise ValueError(f"memory LLM returned non-dict: {type(parsed).__name__}")

        extracted = {
            "first_research_question": str(
                parsed.get("first_research_question", "") or ""
            ).strip()[:600] or first_q,
            "recent_topics": [
                str(t).strip()[:80]
                for t in (parsed.get("recent_topics") or [])
                if isinstance(t, str) and t.strip()
            ][:3],
            "prior_answer_summary": str(
                parsed.get("prior_answer_summary", "") or ""
            ).strip()[:600],
            "open_scope_stack": [
                str(t).strip()[:120]
                for t in (parsed.get("open_scope_stack") or [])
                if isinstance(t, str) and t.strip()
            ][:4],
            "main_domain": str(parsed.get("main_domain", "") or "").strip()[:120],
            "cited_sources_summary": _cited_sources_compact(
                prior_answer.get("sources") or []
            ),
        }

        elapsed = int((time.time() - t0) * 1000)
        sys.stderr.write(
            f"[memory] first_q=\"{extracted['first_research_question'][:60]}\" "
            f"recent_topics={extracted['recent_topics']} "
            f"main_domain=\"{extracted['main_domain']}\" "
            f"open_scope={len(extracted['open_scope_stack'])} "
            f"elapsed_ms={elapsed}\n"
        )
        sys.stderr.flush()
        return extracted
    except Exception as e:
        sys.stderr.write(f"[memory] extraction failed, falling back: {e}\n")
        sys.stderr.flush()
        return _default_memory(first_q, prior_answer)


def memory_node(state: Any) -> dict:
    """LangGraph node wrapper. Only runs when
    `DECIPHER_USE_NEW_PLANNER` is enabled at the graph level (the graph
    is responsible for including or skipping this node). Writes the
    extracted memory to `state.conversation_memory` and emits a single
    SSE status so the user sees that context awareness is happening.
    """
    history = state.get("history", []) or []
    memory = extract_conversation_memory(history)
    events: list[dict] = []
    if memory.get("first_research_question"):
        events.append({
            "type": "status",
            "message": "Loading conversation context...",
        })
    return {
        "conversation_memory": memory,
        "pending_events": events,
    }
