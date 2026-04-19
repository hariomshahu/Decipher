"""
Query classifier for the Decipher Agent.

One fast Nova Pro call at the start of the pipeline routes the query into one
of four bins. This replaces the brittle regex-based `_is_simple_query` helper
and lets the downstream nodes pick the right strategy without guessing.

Bins:
  - conversational : greetings, thanks, clarifications, gibberish. No tools.
  - realtime       : current weather / stock price / live score / "right now".
                     Requires web_search + web_page_read; answer is 2-4 sents.
  - simple_fact    : single-fact questions (what is X, when is Y, how much Z,
                     definitions). Answer is 2-4 sentences with 1-3 citations.
  - research       : multi-aspect analytical questions. Needs KB + web and
                     the full map-reduce synthesis with many citations.
"""

from __future__ import annotations

import json
import re
import sys
import time

from app.services.llm import call_nova_pro, parse_json_response


_ALLOWED_TYPES = {"conversational", "realtime", "simple_fact", "research"}

_OBVIOUS_GREETING_RE = re.compile(
    r"^\s*(hi+|hey+|hello+|yo+|sup|howdy|thanks|thank\s+you|thx|ok|okay|"
    r"cool|nice|gm|gn|bye|good\s+(morning|afternoon|evening|night))\b"
    r"[\s!.?]*$",
    re.IGNORECASE,
)

_GIBBERISH_RE = re.compile(r"^[a-z]{1,6}$", re.IGNORECASE)


def _fast_pre_check(query: str) -> str | None:
    """Return a type if the query obviously matches a bin without needing an
    LLM call. Otherwise return None and let the classifier run."""
    q = query.strip()
    if not q:
        return "conversational"
    if len(q) < 3:
        return "conversational"
    if _OBVIOUS_GREETING_RE.match(q):
        return "conversational"
    if _GIBBERISH_RE.match(q) and not q.lower() in {"why", "how", "who", "what", "when"}:
        return "conversational"
    return None


_CLASSIFIER_PROMPT = """You are a routing classifier and follow-up resolver for a RAG assistant built on USAID's international-development knowledge base (reports, evaluations, and program documents on global health, agriculture, governance, humanitarian aid, nutrition, education, climate, economic development, etc.). The assistant also has live web search for general-purpose questions.

Given the user's latest message and any prior conversation, produce THREE outputs:

(1) `type` — one of four routing buckets (below).
(2) `resolved_query` — a self-contained version of the question that can be used for tool calls even without the conversation context (expanding pronouns, implicit references, topic shifts).
(3) `requires_kb` — true if the USAID international-development knowledge base is likely to contain relevant material, false if the query is clearly outside that domain (e.g. stock prices, sports, consumer products, celebrities, general tech news, weather, finance). When in doubt for ambiguous research queries, choose true.

User's latest message: {query}

{history_line}

Types (pick exactly one):

- "conversational" — greetings ("hi", "hello"), thanks, gibberish, meta questions about the assistant itself ("who are you", "what can you do"), OR short follow-ups that are just acknowledgements ("ok", "thanks", "got it"). No retrieval needed. CRITICAL: if the short message is a follow-up question that inherits a topic from the prior turn (e.g. "tomorrow?" after a weather question, "and for 2024?" after a stats question, "what about India?" after a country comparison), this is NOT conversational — classify it using the PREVIOUS turn's domain.

- "realtime" — asks about CURRENT/LIVE information that changes by the hour or minute: today's weather, current temperature, current stock price, live score, "right now", "currently". These REQUIRE a live web fetch. Follow-ups like "tomorrow?" or "and on Monday?" after a weather question stay "realtime".

- "simple_fact" — a single-fact question answerable in 2-4 sentences from 1-3 sources. Examples: "what is the capital of France", "who is the CEO of Microsoft", "when was USAID founded", "define stunting", "how tall is Mount Everest". NOT time-sensitive.

- "research" — a multi-aspect analytical question that benefits from multiple sources and a structured multi-section answer. Examples: "most effective interventions for malnutrition", "compare approaches to X", "analyze Y", "how did Z evolve". Short follow-ups after a research answer ("what about school-based interventions?", "more details?") are also "research".

`requires_kb` guidance:
- TRUE for: international development, global health, nutrition, food security, agriculture in developing countries, humanitarian aid, USAID programs, developing-country governance/education/economics, climate adaptation, refugee crises, gender in development.
- FALSE for: stock prices and finance, sports, celebrities, consumer tech products, weather, generic coding/tech how-tos, pop culture, general US/European news, cryptocurrency prices, entertainment.
- `realtime` and `conversational` → ALWAYS false (KB is never the right tool).
- `simple_fact` → usually false unless the fact is clearly development-related (e.g. "when was USAID founded" → true; "how tall is Everest" → false).

Edge cases:
- "current price of nvidia stock" → type=realtime, requires_kb=false
- "what is the temperature in chicago" → type=realtime, requires_kb=false
- "What are the projected growth trends for TCS stock in the next fiscal year?" → type=research, requires_kb=false (Indian IT stock, outside development domain)
- "most effective interventions for malnutrition in children under 5" → type=research, requires_kb=true
- "how did USAID's approach to food security evolve" → type=research, requires_kb=true
- "compare Python and Go for web servers" → type=research, requires_kb=false
- After a weather question, "tomorrow?" → type=realtime, requires_kb=false, resolved_query="weather forecast tomorrow in <place from prior turn>"
- After a TCS stock research answer, "what about Infosys?" → type=research, requires_kb=false
- "hi" → conversational, requires_kb=false

The `resolved_query` field rules:
- If the user's message is already self-contained, set `resolved_query` to the message verbatim (fix obvious typos like "prixce"→"price" or "chiago"→"chicago").
- If the user's message is a follow-up that inherits context, REWRITE it as a full self-contained question using the prior turn's topic, place, or domain.
- If the message is purely conversational (greeting/thanks), set `resolved_query` to empty string.

Respond with ONLY a JSON object, no preamble:

{{"type": "conversational|realtime|simple_fact|research", "reason": "brief one-sentence justification", "resolved_query": "self-contained version of the question, or empty string for conversational", "requires_kb": true|false}}"""


def classify_query(
    query: str, history_summary: str = ""
) -> tuple[str, str, str, bool]:
    """Return (type, reason, resolved_query, requires_kb).

    `resolved_query` is a self-contained, context-expanded version of the
    query suitable for tool calls. For conversational messages it's "".
    `requires_kb` is True when the USAID development KB is likely relevant.
    Never raises; on any failure falls back to ('research', reason, query,
    True) because both over-synthesizing and over-searching the KB are
    safer than under-answering.
    """
    pre = _fast_pre_check(query)
    if pre:
        resolved = "" if pre == "conversational" else query
        return pre, "fast-path", resolved, False

    history_line = ""
    if history_summary:
        history_line = (
            "Prior conversation (use this to resolve follow-ups and pronouns):\n"
            f"{history_summary[-1500:]}"
        )

    prompt = _CLASSIFIER_PROMPT.format(query=query, history_line=history_line)

    t0 = time.time()
    try:
        raw = call_nova_pro(
            prompt,
            system_prompt=(
                "You are a precise query-routing classifier and follow-up "
                "resolver. Return valid JSON only."
            ),
            max_tokens=350,
            temperature=0.0,
        )
        parsed = parse_json_response(raw) or {}
        qtype = str(parsed.get("type", "")).strip().lower()
        reason = str(parsed.get("reason", ""))[:200]
        resolved = str(parsed.get("resolved_query", "") or "").strip()
        requires_kb_raw = parsed.get("requires_kb", None)
        if isinstance(requires_kb_raw, str):
            requires_kb = requires_kb_raw.strip().lower() in ("true", "yes", "1")
        else:
            requires_kb = bool(requires_kb_raw) if requires_kb_raw is not None else True
        if qtype not in _ALLOWED_TYPES:
            sys.stderr.write(
                f"[classify] unexpected type={qtype!r}, falling back to 'research'\n"
            )
            qtype = "research"
        if qtype in ("conversational", "realtime"):
            requires_kb = False
        if not resolved and qtype != "conversational":
            resolved = query
        elapsed = int((time.time() - t0) * 1000)
        sys.stderr.write(
            f'[classify] query="{query[:80]}" type={qtype} '
            f'requires_kb={requires_kb} resolved="{resolved[:80]}" '
            f'elapsed_ms={elapsed}\n'
        )
        sys.stderr.flush()
        return qtype, reason, resolved, requires_kb
    except Exception as e:
        sys.stderr.write(f"[classify] failed, defaulting to research: {e}\n")
        return "research", f"classifier error: {e}", query, True
