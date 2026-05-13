"""
Planner node for the Decipher Agent — Phase 1 of the role-based redesign.

The Planner owns INTENT. It produces a typed `IntentPlan` describing:

- `intent`                 — conversational | realtime | simple_fact | research | clarify
- `scope_signal`           — reset | broaden | narrow | continue | fresh
- `resolved_query`         — self-contained context-expanded query for tool calls
- `needs_clarification`    — true when the follow-up is ambiguous enough that
                             we should ask the user before retrieving
- `clarification_candidates` — 2-3 {label, question} alternatives for the Clarifier
- `retrieval_plan`         — [{sub_question, rationale, preferred_tools, must_cover}]
                             (used only when intent == "research")
- `requires_kb`            — whether the USAID dev KB is in-domain
- `answer_style`           — concise | deep_research | recommendation | clarify_only
- `reason`                 — one-sentence justification (for logs, not the UI)

Unlike the old `classify_query`, the Planner:

1. Reads the FULL conversation memory object produced by `memory.extract`,
   not just the tail 1500 chars of `history_summary`. This is what fixes
   the Chile scope-reset bug.
2. Has an explicit `scope_signal` output that lets the `resolved_query`
   fall back to the `first_research_question` when the user broadens or
   resets the scope.
3. Can choose `intent=clarify` when the follow-up genuinely has multiple
   valid interpretations.
4. Produces a retrieval plan so the Researcher (Phase 4) doesn't have to
   improvise tool choices.

Fails open: on any exception returns a safe default plan treating the
query as research, requires_kb=True — the existing pipeline will still
run correctly.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import Any

from app.services.llm import call_nova_pro, parse_json_response


_ALLOWED_INTENTS = {
    "conversational",
    "realtime",
    "simple_fact",
    "research",
    "clarify",
}

_ALLOWED_SCOPE_SIGNALS = {"reset", "broaden", "narrow", "continue", "fresh"}

_ALLOWED_ANSWER_STYLES = {"concise", "deep_research", "recommendation", "clarify_only"}


def _recommend_pivot_enabled() -> bool:
    """``DECIPHER_INTERVENTION_RECOMMEND`` controls whether the planner
    is allowed to emit ``answer_style="recommendation"`` and whether
    the retrieval plan is allowed to list ``intervention_finder`` as a
    preferred tool.

    Default ON. Set to ``0``/``false``/``off``/``no`` to roll back: the
    planner normalization will downgrade ``recommendation`` to
    ``deep_research`` and strip ``intervention_finder`` from
    ``preferred_tools``, restoring exactly the pre-pivot behavior.

    Single source of truth: every layer that branches on the new
    ``recommendation`` style (researcher tool policy, agent first-turn
    block, writer style note) sees a normalized plan, so flipping this
    one flag is enough to disable the pivot end-to-end."""
    return (os.environ.get("DECIPHER_INTERVENTION_RECOMMEND", "1") or "").strip().lower() not in (
        "0", "false", "off", "no",
    )


def _direct_answer_trivial_enabled() -> bool:
    """``DECIPHER_DIRECT_ANSWER_TRIVIAL`` controls whether the planner
    is allowed to emit ``requires_retrieval=false`` on trivial
    simple_fact queries (arithmetic, named constants, stable
    definitions answerable from model knowledge).

    Default ON. Set to ``0``/``false``/``off``/``no`` to roll back:
    the planner normalization forces ``requires_retrieval=true`` on
    every plan, so the agent first-turn keeps mandating a
    ``web_search`` call exactly as it did before this fix. The agent
    branches off the normalized plan, so flipping this flag is
    enough to disable the no-retrieval path end-to-end."""
    return (os.environ.get("DECIPHER_DIRECT_ANSWER_TRIVIAL", "1") or "").strip().lower() not in (
        "0", "false", "off", "no",
    )


_OBVIOUS_GREETING_RE = re.compile(
    r"^\s*(hi+|hey+|hello+|yo+|sup|howdy|thanks|thank\s+you|thx|ok|okay|"
    r"cool|nice|gm|gn|bye|good\s+(morning|afternoon|evening|night))\b"
    r"[\s!.?]*$",
    re.IGNORECASE,
)

_GIBBERISH_RE = re.compile(r"^[a-z]{1,6}$", re.IGNORECASE)


# Short imperative / reference patterns that, when combined with an
# uploaded file, should deterministically route to the Researcher
# (upload_analyzer) instead of the Clarifier. The file *is* the context
# — asking "what do you want explained?" is a worse UX than reading it.
#
# Verb / phrase matcher: matches the BEGINNING of the query.
_UPLOAD_IMPERATIVE_RE = re.compile(
    # Permissive suffix `\w*` on each verb stem tolerates typos and
    # inflections: "explain", "explains", "explaining", "explainin"
    # (missing g), "summarise"/"summarize"/"summarizing", "analysing",
    # "reviewed", "describing", "outlining", etc.
    r"^\s*(?:please\s+|pls\s+|kindly\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|hey,?\s+)?(?:"
    r"explain\w*(?:\s+(?:this|it))?|"
    r"summar(?:is|iz)\w*(?:\s+(?:this|it))?|"
    r"tl;?dr|"
    r"analy[sz]\w*(?:\s+(?:this|it))?|"
    r"review\w*(?:\s+(?:this|it))?|"
    r"read(?:s|ing)?(?:\s+(?:this|it|through))?|"
    r"unpack\w*(?:\s+(?:this|it))?|"
    r"describ\w*(?:\s+(?:this|it))?|"
    r"outlin\w*(?:\s+(?:this|it))?|"
    r"break\s+(?:it|this|them)\s+down|"
    r"breakdown|"
    r"walk\s+me\s+through(?:\s+(?:this|it))?|"
    r"go\s+(?:through|over)(?:\s+(?:this|it))?|"
    r"tell\s+me\s+(?:about|what)\b|"
    r"(?:give\s+me\s+|provide\s+|i\s+(?:want|need)\s+)?(?:a\s+|an\s+)?(?:summary|overview|recap|brief|synopsis|digest|gist)\w*|"
    r"(?:key|main|important|top)\s+(?:points?|takeaways?|findings?|ideas?|highlights?|themes?)\b|"
    r"what(?:'s|\s+is)\s+(?:this|it|in\s+(?:this|the)\s+(?:doc|document|file|pdf|slide|attachment|lecture))|"
    r"what\s+does\s+(?:this|that|the|my)\b[\w\s]{0,30}?\s+(?:say|cover|discuss|contain|show|tell|talk\s+about)|"
    r"what(?:'s|\s+is|\s+are)\s+(?:it|this|they|these)\s+about"
    r")[\s\S]{0,200}$",
    re.IGNORECASE,
)

# Detail / depth-request signals — when paired with an attached file,
# these flip the writer from the concise upload path (1-3 sentences
# per file) to the full research path, and also unlock KB+web probes
# so we can enrich the answer with outside context.
_DETAIL_REQUEST_RE = re.compile(
    r"\b(?:"
    r"in\s+(?:full\s+)?detail|"
    r"more\s+detail(?:s|ed)?|"
    r"detailed\b|"
    r"elaborat\w*|"
    r"expand\w*|"
    r"deep\s+dive|"
    r"go\s+deep(?:er)?|"
    r"deeper\b|"
    r"thorough\w*|"
    r"comprehensive\w*|"
    r"in\s+depth|"
    r"longer\s+(?:version|explanation|answer)|"
    r"fully\s+explain\w*|"
    r"full\s+(?:analysis|breakdown|explanation)|"
    r"dig\s+in(?:to)?(?:\s+it)?|"
    r"more\s+on\s+(?:this|it|that)"
    r")\b",
    re.IGNORECASE,
)

# Back-stop: the user sent a short query that REFERS to the attached
# artifact by pronoun or noun, even without a recognizable imperative
# verb (e.g. "about it", "of the pdf", "the lecture content"). Only
# applied to short queries (<= 12 words) to avoid hijacking substantive
# queries that happen to contain a pronoun.
_UPLOAD_REFERENCE_RE = re.compile(
    r"\b(?:this|it|that|"
    r"the\s+(?:doc|document|file|pdf|slide|slides|attachment|lecture|paper|upload)|"
    r"my\s+(?:doc|document|file|pdf|slide|slides|upload|attachment|lecture|paper)|"
    r"(?:the\s+)?uploaded\s+(?:file|doc|document|pdf)|"
    r"attached\s+(?:file|doc|document|pdf)"
    r")\b",
    re.IGNORECASE,
)


_PLANNER_PROMPT = """You are the INTENT PLANNER of a multi-turn RAG agent. You are the first node after context loading and before any retrieval. Your decisions drive EVERY downstream node, so precision matters more than speed.

## The agent's knowledge base

The agent has a domain knowledge base focused on USAID international-development documents: reports, evaluations, assessments, and program documents on global health, agriculture, nutrition, humanitarian aid, governance in developing countries, refugee crises, climate adaptation, gender in development, etc. It also has live web search for topics outside that domain.

## Inputs you are given

1. `query` — the user's latest message (verbatim).
2. `conversation_memory` — a compact structured record of this session:
   - `first_research_question`: the FIRST substantive user question of this session (the original top-level topic the conversation started with).
   - `recent_topics`: up to 3 narrow topics the conversation has drilled into recently.
   - `prior_answer_summary`: what the last assistant turn said.
   - `open_scope_stack`: broader topics that were introduced but not yet fully resolved.
   - `main_domain`: short domain label for the session.
3. `history_text` — the last few turns of the conversation verbatim.
4. `attached_documents` — a list of files the user uploaded on THIS turn. Each item has filename, page count, and a short text preview. On most turns this is empty.

## What you MUST produce

A single JSON object with these fields (all required, no extras):

```
{{
  "intent": "conversational" | "realtime" | "simple_fact" | "research" | "clarify",
  "scope_signal": "reset" | "broaden" | "narrow" | "continue" | "fresh",
  "resolved_query": "<self-contained expanded query>",
  "needs_clarification": true | false,
  "clarification_candidates": [
    {{"label": "short label", "question": "full restated question option A"}},
    {{"label": "short label", "question": "full restated question option B"}}
  ],
  "retrieval_plan": [
    {{
      "sub_question": "focused sub-question",
      "rationale": "why this sub-question",
      "preferred_tools": ["knowledge_base_search" | "web_search" | "web_page_read" | "intervention_finder"],
      "must_cover": ["term or entity", "..."]
    }}
  ],
  "requires_kb": true | false,
  "requires_retrieval": true | false,
  "upload_primary": true | false,
  "answer_style": "concise" | "deep_research" | "recommendation" | "clarify_only",
  "reason": "one-sentence justification of all the above"
}}
```

## Intent definitions (pick EXACTLY one)

- `conversational` — greetings, thanks, small talk, meta ("who are you"), pure acknowledgements. No retrieval. `answer_style=concise`, `retrieval_plan=[]`, `resolved_query=""`.
- `realtime` — asks for CURRENT/LIVE information that changes by the hour: today's weather, current stock price, live score, "right now". Requires web_search + web_page_read. `answer_style=concise`.
- `simple_fact` — single-fact question answerable in 2-4 sentences (definitions, stable facts, single numbers). `answer_style=concise`.
- `research` — multi-aspect analytical question that benefits from a structured multi-section answer with many citations. `answer_style=deep_research` by default; see the `recommendation` rule below for when to upgrade.
- `clarify` — the follow-up is ambiguous (multiple antecedents, unclear scope, or mismatched domain). `answer_style=clarify_only`. ONLY use this when at least TWO of the `clarification_candidates` are genuinely plausible interpretations — do NOT use clarify as a cop-out when the intent is actually obvious.

## `answer_style = "recommendation"` rule (research only)

When `intent = "research"` AND the user is asking what interventions to take / what works / how to address a problem AND a specific context is identifiable in the query (country, region, target population, sector, or named program area), set `answer_style = "recommendation"` instead of `deep_research`.

Trigger phrasings (non-exhaustive): "intervention(s) to tackle X", "how to address X in Y", "what works for X", "best ways to reduce X", "recommend X for Y", "what should we do about X", "design a program for X in Y", "ideas for tackling X".

When you set `answer_style = "recommendation"`:
- Include AT LEAST ONE sub-question in `retrieval_plan` whose `preferred_tools` lists `intervention_finder` first (or alongside `knowledge_base_search`). The agent will use it to surface evidence-backed interventions from prior projects in similar contexts.
- The downstream writer will reframe each section as recommendation cards grounded in past projects and replace the "Bottom line" closing with "Next steps". Make sure your sub-questions describe concrete intervention buckets (treatment, prevention, community-based, etc.) rather than literature-review angles.

Do NOT use `recommendation` when:
- The user is asking for evidence neutrally ("what does research show about malnutrition", "literature review on CMAM"). Use `deep_research`.
- No specific context is identifiable (e.g. "what is malnutrition"). Use `deep_research` or `simple_fact` as appropriate.
- The query is realtime/conversational/clarify.

## Scope-signal definitions — THIS IS THE KEY FIX

Look at `query` vs `first_research_question` and `recent_topics`:

- `fresh` — brand-new topic with no conversational anchor (or no history). The session's first substantive question is always `fresh`.
- `continue` — the user is continuing on EXACTLY the topic of the last assistant turn (e.g. "tell me more", "can you elaborate", "tomorrow?"). resolved_query should inherit the last narrow topic.
- `narrow` — the user is drilling into a specific sub-aspect of the current topic (e.g. after an answer listing many interventions: "what about CMAM specifically?"). resolved_query should combine the current topic with the new narrowing constraint.
- `broaden` — the user is pulling BACK OUT to a broader view of the current topic (e.g. after a narrow Chile discussion: "what about other countries too?"). resolved_query should restore the broader scope.
- `reset` — THE CRITICAL CASE. The user's message implies they want to go back to (or stay at) the ORIGINAL top-level question, even if the recent conversation drilled into a sub-topic. Signals include:
  - Words like "all", "every", "overall", "in general", "comprehensive", "full", "proposal of all".
  - Phrases like "make a proposal", "give a full answer", "summarize everything", "list all".
  - An explicit shift of topic that matches `first_research_question` more than `recent_topics`.
  When scope_signal = "reset" AND `first_research_question` is non-empty, your `resolved_query` MUST be the first research question (lightly reworded if the user added new constraints), NOT the last narrow sub-topic.

## `resolved_query` rules

- For `conversational`: empty string.
- For `fresh`: the user's query verbatim (fix obvious typos).
- For `continue` / `narrow` / `broaden`: rewrite the user's query into a self-contained sentence incorporating the last topic from `recent_topics` or `prior_answer_summary`. Example: if the user says "tomorrow?" after a Chicago-weather question, resolved_query = "Weather forecast for tomorrow in Chicago".
- For `reset`: snap back to `first_research_question`, with any added constraints from the user's new message. Example: session started with "most effective interventions to solve malnutrition in children under 5", conversation narrowed into "Chile targeted program", user says "make a proposal of all interventions we can take" — `resolved_query` = "Comprehensive proposal of all effective interventions to solve malnutrition in children under 5 (across treatment, prevention, community, and policy levers)".
- Keep resolved_query under 250 characters.

## `needs_clarification` rules

Set true ONLY when ALL of these hold:
- The message is short (under 12 words) AND contains an unresolved pronoun ("it", "that", "those") or a vague phrase ("more on this", "dig deeper").
- The conversation has TWO OR MORE plausible antecedents (e.g. the last answer discussed multiple programs and the user says "tell me about it").
- No `scope_signal` confidently resolves the ambiguity.
Otherwise set false. Prefer making a confident resolution over asking. Over-clarification is a worse UX than occasionally picking the more likely interpretation.

When true, emit 2-3 `clarification_candidates` describing the plausible interpretations. When false, leave `clarification_candidates=[]`.

## `requires_kb` guidance

- TRUE for: international development, global health, nutrition, food security, humanitarian aid, USAID programs, developing-country governance/education/economics, climate adaptation, refugee crises, gender in development.
- FALSE for: stock prices and finance, sports, celebrities, consumer tech products, weather, generic coding/tech how-tos, pop culture, general US/European news, cryptocurrency prices, entertainment.
- `realtime` and `conversational` → ALWAYS false.
- `simple_fact` → false unless clearly development-related.

## `requires_retrieval` guidance — DEFAULT TRUE, set FALSE only on trivial queries

`requires_retrieval` controls whether the agent must call any retrieval tool (web_search, knowledge_base_search, etc.) on the first turn, OR whether it can answer directly from model knowledge with empty `sources`. Default to TRUE; set FALSE only for the narrow trivial cases below.

Set `requires_retrieval = false` ONLY when ALL of these hold:
- `intent = simple_fact` or `intent = conversational` (NEVER for `realtime`, `research`, or `clarify`).
- The answer is reliably reproducible from a competent LLM's parametric knowledge — no fresh data, no jurisdiction-specific facts, no domain expertise dependency.
- The query is one of these trivial categories:
  - **Pure arithmetic / unit conversion** the model can compute deterministically (e.g. "what is 2+3", "convert 5 km to miles", "what is 15% of 240").
  - **Universally-known constants** (e.g. "speed of light", "boiling point of water in Celsius", "number of continents", "value of pi to 4 decimals").
  - **Stable definitions of common acronyms or terms** that have a single accepted meaning the model already knows (e.g. "what does CMAM stand for", "what is RUTF", "define epidemiology"). NOT for definitions where authoritative attribution matters (e.g. legal definitions, policy definitions, contested clinical definitions).
  - **Trivial language tasks** (translation of a single common word, spelling, simple grammar).

Set `requires_retrieval = true` (the default) whenever ANY of these hold:
- `intent = realtime` (always — live data needs fresh sources).
- `intent = research` (always — multi-aspect answers need cited evidence).
- `intent = clarify` (always — clarifier doesn't gate retrieval).
- The query asks about a specific country, organization, person, program, dataset, statistic, year, version, or named entity. Examples: "population of Niger" (FALSE looks tempting but the number drifts year-over-year — keep TRUE), "GDP of Kenya in 2024", "what is USAID's BHA budget", "who is the current SecGen of the UN".
- The answer requires authoritative attribution because the user might cite it (most development questions, most policy questions, most scientific claims).
- You're not >95% sure the model would produce the correct answer unaided.

When in doubt, set TRUE. Over-retrieval costs latency; under-retrieval costs accuracy and trust — accuracy wins.

For `conversational`, `requires_retrieval` is moot (the agent never retrieves on conversational turns) — emit `false` for consistency.
For `realtime` and `research`, ALWAYS emit `true`.

## Rules when documents are attached — READ THIS SECTION CAREFULLY

When `attached_documents` is non-empty, the attached file(s) ARE the primary context. The user did the work of uploading them — they almost always want the file(s) read, not a generic KB/web search. Do NOT ask them to clarify. Do NOT send the query to the knowledge base or the web unless the file(s) clearly lack the info.

### Tolerate typos and ambiguity aggressively

The user may misspell, drop letters, or write in pidgin/broken English ("explainin", "expalin", "sumarize", "tldr pls", "what", "explain it bro", "what is in here"). Treat ANY short query alongside an upload as "the user wants this file explained", unless the query is clearly a greeting ("hi", "hello", "thanks") or clearly a substantive research question that has NOTHING to do with documents (e.g. "what are the most effective interventions to solve malnutrition in children under 5" — that's a full research question, even with a file attached, and you should combine both).

### Decision rule (apply in order)

1. If the query is a pure greeting or acknowledgement ("hi", "ok", "thanks") → `intent="conversational"`, ignore the upload.
2. Otherwise if the query is short (≤ ~12 words) or is a short imperative like "explain", "summarize", "summarise", "summarize this", "analyze", "analyse", "review", "tldr", "tl;dr", "describe", "outline", "walk me through", "unpack", "read this", "what's in this file", "what does this say", "key points", OR is an obvious typo/inflection of any of those (e.g. "explainin", "explaining", "summarising", "analyse"):
   - Set `intent = "research"` (NEVER `clarify`).
   - Set `needs_clarification = false` and `clarification_candidates = []`.
   - Set `upload_primary = true`.
   - Set `requires_kb = false` (filename tokens like "CS581_Lecture" or "PN-AAC-669" frequently collide with unrelated KB docs — do NOT search the KB on a short upload-imperative query).
   - Set `resolved_query` to a self-contained paraphrase that names the file(s) AND corrects obvious typos in the verb, e.g. "Explain the attached document 'Appointment Scheduled.pdf'" or "Summarize the three attached reports: A.txt, B.txt, C.txt".
   - Set the FIRST sub_question in `retrieval_plan` to target the upload(s), with `preferred_tools = ["upload_analyzer"]`. If multiple files are attached, the sub_question should explicitly say "each file" or list them.
3. Otherwise (the query is a substantive research question that happens to have a file attached — e.g. "how does this relate to WASH programs in sub-Saharan Africa?"):
   - Set `intent = "research"`, `upload_primary = true`, but ALSO include KB/web sub-questions if the topic is in-domain. The upload is still the anchor.

### What NOT to do when a file is attached

- NEVER emit `intent = "clarify"` — the file IS the context.
- NEVER emit `requires_kb = true` for a short imperative or typo — the filename will collide with unrelated KB documents and the user will see off-topic sources.
- NEVER omit `upload_primary = true` on an upload turn — without it the writer won't switch to the concise per-file summary path.

## `retrieval_plan` (research only)

For `research` queries ONLY, emit 3-5 distinct sub-questions, each with rationale, preferred tools, and a `must_cover` list of entities/terms the retrieval must hit. For other intents, return `retrieval_plan=[]`.

Allowed `preferred_tools`: `knowledge_base_search`, `web_search`, `web_page_read`, `upload_analyzer`, `intervention_finder` (use `intervention_finder` only when `answer_style="recommendation"`).

Good retrieval_plan for "most effective interventions to solve malnutrition in children under 5" (recommendation framing — there is a clear context: "children under 5", and the verb is "interventions"):
```
[
  {{"sub_question": "Evidence-backed interventions for under-5 malnutrition (cross-project comparison)", "rationale": "Surface what worked in prior similar projects, with evidence strength", "preferred_tools": ["intervention_finder", "knowledge_base_search"], "must_cover": ["intervention", "evidence", "recovery"]}},
  {{"sub_question": "Acute malnutrition treatment (CMAM, RUTF, therapeutic feeding)", "rationale": "Core treatment evidence", "preferred_tools": ["knowledge_base_search", "web_search"], "must_cover": ["CMAM", "RUTF", "recovery rate"]}},
  {{"sub_question": "Preventive nutrition (complementary feeding, micronutrient supplementation, breastfeeding)", "rationale": "Prevention pillar", "preferred_tools": ["knowledge_base_search"], "must_cover": ["breastfeeding", "stunting"]}},
  {{"sub_question": "Community-based and multisectoral interventions (BCC, WASH, food security)", "rationale": "Structural drivers", "preferred_tools": ["knowledge_base_search", "web_search"], "must_cover": ["BCC", "WASH"]}},
  {{"sub_question": "Implementation, coverage, and scaling evidence", "rationale": "So/what for policy", "preferred_tools": ["web_search"], "must_cover": ["scale", "coverage"]}}
]
```
For this query, `answer_style="recommendation"`.

## Worked examples (follow these patterns)

- Query="hi", any history → `intent=conversational, scope_signal=fresh, resolved_query="", requires_kb=false, requires_retrieval=false, retrieval_plan=[]`.
- Query="what is 2+3" → `intent=simple_fact, scope_signal=fresh, resolved_query="what is 2+3", requires_kb=false, requires_retrieval=false, retrieval_plan=[]` (pure arithmetic, model answers directly with no sources).
- Query="what does CMAM stand for" → `intent=simple_fact, requires_kb=false, requires_retrieval=false` (stable definition).
- Query="population of Niger" → `intent=simple_fact, requires_kb=true, requires_retrieval=true` (entity-specific number, drifts over time, attribution matters).
- Query="current weather in chicago", no history → `intent=realtime, scope_signal=fresh, resolved_query="current weather in Chicago", requires_kb=false, requires_retrieval=true, retrieval_plan=[]`.
- Query="tomorrow?" after a Chicago-weather answer → `intent=realtime, scope_signal=continue, resolved_query="weather forecast tomorrow in Chicago", requires_kb=false, requires_retrieval=true`.
- Query="current price of nvidia stock" → `intent=realtime, scope_signal=fresh, resolved_query="current price of NVIDIA stock (NVDA)", requires_kb=false, requires_retrieval=true`.
- Query="What factors have contributed to the recent changes in NVIDIA's stock price?" → `intent=research, scope_signal=narrow, requires_kb=false, requires_retrieval=true`, retrieval_plan over market-driver sub-questions.
- Query="tell me more" after an Apple-stock answer, when the last answer discussed ONE clear topic → `intent=research, scope_signal=continue, needs_clarification=false, resolved_query="detailed factors driving Apple stock growth"`.
- Query="tell me about it" after an answer discussing THREE distinct programs → `intent=clarify, needs_clarification=true, clarification_candidates=[{{"label": "...", "question": "..."}}, ...]`.
- Session started with "most effective interventions to solve malnutrition in children under 5", then the conversation drilled into a specific Chile program, then user says "can you make a proposal highlighting all interventions we can take" → `intent=research, scope_signal=RESET, requires_kb=true, resolved_query="Comprehensive proposal of all effective interventions to solve malnutrition in children under 5 across treatment, prevention, and community-based approaches"`. NOT a Chile-only answer.
- Query="What are the projected growth trends for TCS stock in the next fiscal year?" → `intent=research, requires_kb=false, scope_signal=fresh`.

## Your inputs NOW

User's latest message:
---
{query}
---

Conversation memory (JSON):
{memory_json}

Recent conversation (full text, may be empty on first turn):
---
{history_text}
---

Attached documents this turn:
---
{upload_section}
---

Return ONLY the JSON object. No preamble. No markdown fences. No trailing commentary."""


def _fast_pre_check(
    query: str,
    uploaded_files: list[dict] | None = None,
) -> dict | None:
    """Return a fully-formed IntentPlan if the query obviously matches a bin
    without needing an LLM call. Otherwise return None.

    Order matters: greetings and gibberish still win even when a file is
    attached (a user who uploads a PDF and says "hi" is just saying hi).
    The upload-imperative fast-path only triggers for substantive short
    imperatives like "explain" / "summarize" / "analyze".
    """
    q = (query or "").strip()
    if not q:
        return _conversational_plan("empty message")
    if len(q) < 3:
        return _conversational_plan("too-short message")
    if _OBVIOUS_GREETING_RE.match(q):
        return _conversational_plan("obvious greeting")

    # Upload fast-paths (checked BEFORE gibberish so that tokens like
    # "tldr"/"idk" don't get misclassified as gibberish when a file is
    # attached — in that context they almost always mean "summarize
    # this file").
    if uploaded_files:
        # Depth signal: "explain in detail", "elaborate", "deep dive",
        # "more detail", etc. → route to the full research writer AND
        # schedule KB+web probes so the answer can be enriched with
        # outside context.
        detail_requested = bool(_DETAIL_REQUEST_RE.search(q))
        depth = "detailed" if detail_requested else "concise"

        if _UPLOAD_IMPERATIVE_RE.match(q):
            return _upload_research_plan(
                q, uploaded_files,
                f"short imperative + attached upload (depth={depth})",
                depth=depth,
            )
        if detail_requested and len(q.split()) <= 15:
            return _upload_research_plan(
                q, uploaded_files,
                "detail/elaborate request on attached upload",
                depth="detailed",
            )
        # Back-stop 1: short query that references the attached artifact
        # by pronoun ("tell me about it", "what about this?") even
        # without a clean imperative verb at the start.
        if len(q.split()) <= 12 and _UPLOAD_REFERENCE_RE.search(q):
            return _upload_research_plan(
                q, uploaded_files,
                "short reference to upload (pronoun/noun)",
                depth=depth,
            )
        # Back-stop 2 (typo/ambiguity safety net): the user attached a
        # file AND sent a very short query (<= 6 words). In practice this
        # almost always means "something about the file I just attached"
        # — e.g. "explainin" (typo), "tldr pls", "what", "key points".
        # Forcing KB/web search on such short queries produces filename
        # collisions with unrelated KB docs (the failure mode the user
        # reported: "PN-AAC-669.txt" → EU import regulations + antibiotic
        # journal). Anchor on the upload instead.
        word_count = len(q.split())
        if word_count <= 6:
            return _upload_research_plan(
                q, uploaded_files,
                f"short query ({word_count} words) + attached upload — "
                "assuming user wants the file explained",
                depth=depth,
            )

    if _GIBBERISH_RE.match(q) and q.lower() not in {"why", "how", "who", "what", "when"}:
        return _conversational_plan("gibberish")
    return None


_DEV_DOMAIN_HINTS_RE = re.compile(
    r"\b(?:usaid|aid|foreign\s+aid|development|humanitarian|ngo|pvo|"
    r"global\s+health|malaria|tuberculosis|hiv|nutrition|malnutrition|"
    r"famine|food\s+security|agriculture|smallholder|refugee|resilience|"
    r"wash|sanitation|governance|democracy|stabilization|poverty|"
    r"livelihood|maternal|child\s+health|education|literacy|climate|"
    r"gender|evaluation|monitoring|sub-?saharan|low-?income\s+countries?|"
    r"lmic|middle-?income|acvfa|fao|who|unicef|world\s+bank)\b",
    re.IGNORECASE,
)


def _upload_looks_in_domain(uploaded_files: list[dict] | None) -> bool:
    """Heuristic: does ANY attached file look USAID-development related?

    Checks filename and text_preview for development-domain tokens. Used
    to decide whether to ALSO run KB/web searches alongside
    upload_analyzer — we don't want to KB-search on off-domain uploads
    (appointment notices, resumes, lecture slides) because the filename
    will collide with unrelated KB docs.
    """
    for uf in uploaded_files or []:
        fname = (uf.get("filename") or "").lower()
        preview = (uf.get("text_preview") or "").lower()
        if _DEV_DOMAIN_HINTS_RE.search(preview) or _DEV_DOMAIN_HINTS_RE.search(fname):
            return True
    return False


def _extract_preview_topic(uploaded_files: list[dict] | None) -> str:
    """Pull a short topic string from the uploaded file previews.

    Used as the KB/web search query when augmenting upload_analyzer.
    We deliberately do NOT use the filename (filename tokens like
    'PN-AAJ-463' collide with unrelated KB docs). Preview tokens are
    much more topical.
    """
    tokens: list[str] = []
    for uf in uploaded_files or []:
        preview = (uf.get("text_preview") or "").strip()
        if preview:
            tokens.append(preview[:200])
    joined = " ".join(tokens)[:300].strip()
    return joined


def _upload_research_plan(
    query: str,
    uploaded_files: list[dict],
    reason: str,
    depth: str = "concise",
) -> dict:
    """Deterministic research plan anchored on the attached file(s).

    Used by the fast-path and by the `planner_node` guards. The FIRST
    sub-question always targets `upload_analyzer` so the Researcher
    reads the file before reaching for KB or web.

    depth:
      - "concise" (default): short-imperative "explain" on fresh upload.
        upload_analyzer is mandated. If the upload is in-domain we ALSO
        probe KB+web for context; if the upload is off-domain we still
        probe **web only** (skipping KB to avoid filename collisions
        with unrelated USAID docs) so the summary can be enriched with
        external context the model can't supply on its own.
      - "detailed": user asked for depth ("in detail", "elaborate",
        "deep dive"). Adds KB + web sub-questions so the writer has
        outside context to draw on. Writer routes to the full
        research path (not the concise one).
    """
    filenames = [
        (uf.get("filename") or "").strip()
        for uf in (uploaded_files or [])
        if (uf.get("filename") or "").strip()
    ]
    primary = filenames[0] if filenames else "the attached document"
    q = (query or "").strip() or "explain"
    doc_label = (
        "attached documents" if len(filenames) > 1 else "attached document"
    )
    resolved = (
        f"{q[:1].upper()}{q[1:]} — "
        f"{doc_label}: {', '.join(filenames) if filenames else primary}"
    )[:250]

    if len(filenames) > 1:
        sub_q = (
            f"Extract and explain the key content of EACH uploaded "
            f"document (one analysis per file): "
            f"{'; '.join(filenames[:5])}"
        )
    else:
        sub_q = (
            f"Extract and explain the key content of the uploaded "
            f"document: {primary}"
        )

    retrieval_plan = [
        {
            "sub_question": sub_q,
            "rationale": (
                "User attached file(s) and asked for a short imperative "
                "action (explain/summarize/analyze). Read every attached "
                "upload first; KB/web are auxiliary."
            ),
            "preferred_tools": ["upload_analyzer"],
            "must_cover": filenames[:5],
        },
    ]

    in_domain = _upload_looks_in_domain(uploaded_files)
    preview_topic = _extract_preview_topic(uploaded_files)
    # Schedule supplementary retrieval on the upload's preview topic
    # (NOT the filename — filenames like "PN-AAC-669.txt" collide with
    # unrelated KB docs). KB inclusion is gated PURELY on whether the
    # upload looks in-domain — depth doesn't unlock KB lookup, because
    # KB hits on off-domain topics (cultural-heritage research for a
    # B2B product proposal, etc.) just bloat the answer with irrelevant
    # citations and trip the rigid research-writer scaffolding.
    #
    # - in-domain  → KB + web (any depth).
    # - off-domain → web only (any depth). Detailed-depth off-domain
    #   uploads still get a deeper answer because the writer scales its
    #   length/elaboration off `upload_depth` directly.
    if preview_topic:
        if in_domain:
            retrieval_plan.append({
                "sub_question": (
                    "Relevant external context and prior evidence on the "
                    "topic(s) covered by the uploaded document(s)"
                ),
                "rationale": (
                    "The uploaded document is in-domain. Probe the KB "
                    "and web for related USAID documents, reports, or "
                    "published analyses that can enrich or contextualize "
                    "the upload."
                ),
                "preferred_tools": ["knowledge_base_search", "web_search"],
                "must_cover": [],
            })
        else:
            retrieval_plan.append({
                "sub_question": (
                    "External web context for the topic(s) covered by "
                    "the uploaded document(s)"
                ),
                "rationale": (
                    "Off-domain upload — KB lookup is skipped to avoid "
                    "filename collisions with unrelated USAID docs and "
                    "off-domain noise in the answer. A web pass on the "
                    "preview topic adds useful context (definitions, "
                    "comparable tools, prior art) that the model can't "
                    "reliably supply unaided. Depth (concise vs "
                    "detailed) is honored downstream by the writer."
                ),
                "preferred_tools": ["web_search"],
                "must_cover": [],
            })

    # `requires_kb` is gated purely on in-domain status. Off-domain
    # uploads always skip the KB mandate (regardless of depth) — they
    # get web-only enrichment above, and the writer scales depth from
    # `upload_depth` directly.
    requires_kb = in_domain

    return {
        "intent": "research",
        "scope_signal": "fresh",
        "resolved_query": resolved,
        "needs_clarification": False,
        "clarification_candidates": [],
        "retrieval_plan": retrieval_plan,
        "requires_kb": requires_kb,
        "requires_retrieval": True,
        "answer_style": "deep_research" if depth == "detailed" else "concise",
        "upload_primary": True,
        "upload_depth": depth,
        "upload_in_domain": in_domain,
        "reason": reason,
    }


def _conversational_plan(reason: str) -> dict:
    return {
        "intent": "conversational",
        "scope_signal": "fresh",
        "resolved_query": "",
        "needs_clarification": False,
        "clarification_candidates": [],
        "retrieval_plan": [],
        "requires_kb": False,
        "requires_retrieval": False,
        "answer_style": "concise",
        "reason": reason,
    }


def _safe_research_fallback(query: str, reason: str) -> dict:
    """When everything fails, assume research + KB so the existing pipeline
    produces SOMETHING rather than nothing. Over-fetching is safer than
    under-fetching.
    """
    return {
        "intent": "research",
        "scope_signal": "fresh",
        "resolved_query": query,
        "needs_clarification": False,
        "clarification_candidates": [],
        "retrieval_plan": [],
        "requires_kb": True,
        "requires_retrieval": True,
        "answer_style": "deep_research",
        "reason": reason,
    }


def _normalize_clarification_candidates(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for item in raw[:3]:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label", "") or "").strip()[:60]
        question = str(item.get("question", "") or "").strip()[:300]
        if not question:
            continue
        out.append({"label": label or f"Option {len(out) + 1}", "question": question})
    return out


def _normalize_retrieval_plan(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    allowed_tools = {
        "knowledge_base_search",
        "web_search",
        "web_page_read",
        "upload_analyzer",
    }
    if _recommend_pivot_enabled():
        allowed_tools.add("intervention_finder")
    out: list[dict] = []
    for item in raw[:5]:
        if not isinstance(item, dict):
            continue
        sq = str(item.get("sub_question", "") or "").strip()[:200]
        if not sq:
            continue
        rationale = str(item.get("rationale", "") or "").strip()[:200]
        preferred = [
            t for t in (item.get("preferred_tools") or [])
            if isinstance(t, str) and t in allowed_tools
        ][:3]
        if not preferred:
            preferred = ["knowledge_base_search", "web_search"]
        must_cover = [
            str(c).strip()[:60]
            for c in (item.get("must_cover") or [])
            if isinstance(c, str) and c.strip()
        ][:6]
        out.append({
            "sub_question": sq,
            "rationale": rationale,
            "preferred_tools": preferred,
            "must_cover": must_cover,
        })
    return out


def _normalize_plan(raw: dict, query: str) -> dict:
    """Coerce the raw LLM JSON into a fully valid IntentPlan.

    Enforces allowed enum values, trims lengths, fills in defaults for
    missing fields, and applies a few invariants (conversational can't
    have a retrieval_plan; clarify intent implies needs_clarification=True;
    realtime and conversational always have requires_kb=False).
    """
    intent = str(raw.get("intent", "") or "").strip().lower()
    if intent not in _ALLOWED_INTENTS:
        intent = "research"

    scope_signal = str(raw.get("scope_signal", "") or "").strip().lower()
    if scope_signal not in _ALLOWED_SCOPE_SIGNALS:
        scope_signal = "fresh"

    resolved_query = str(raw.get("resolved_query", "") or "").strip()[:400]
    if intent == "conversational":
        resolved_query = ""
    elif not resolved_query:
        resolved_query = query

    needs_clarification = bool(raw.get("needs_clarification"))
    clarification_candidates = _normalize_clarification_candidates(
        raw.get("clarification_candidates")
    )
    if intent == "clarify":
        needs_clarification = True
        if not clarification_candidates:
            clarification_candidates = [
                {"label": "Option A", "question": query},
                {
                    "label": "Option B",
                    "question": "Could you share more context about what you'd like to know?",
                },
            ]

    if needs_clarification and intent not in ("clarify",):
        intent = "clarify"

    retrieval_plan = (
        _normalize_retrieval_plan(raw.get("retrieval_plan"))
        if intent == "research"
        else []
    )

    requires_kb = bool(raw.get("requires_kb", True))
    if intent in ("conversational", "realtime"):
        requires_kb = False

    answer_style = str(raw.get("answer_style", "") or "").strip().lower()
    if answer_style not in _ALLOWED_ANSWER_STYLES:
        if intent == "research":
            answer_style = "deep_research"
        elif intent == "clarify":
            answer_style = "clarify_only"
        else:
            answer_style = "concise"

    # `recommendation` is only valid for research intent. If the model
    # mis-emits it on a non-research intent, fall back to that intent's
    # natural style.
    if answer_style == "recommendation" and intent != "research":
        if intent == "clarify":
            answer_style = "clarify_only"
        else:
            answer_style = "concise"

    # Feature-flag rollback: if the recommendation pivot is disabled,
    # downgrade the planner's recommendation style to deep_research and
    # strip intervention_finder from the retrieval plan. Every
    # downstream branch keys off `answer_style`, so this single coercion
    # restores pre-pivot behavior end-to-end.
    if not _recommend_pivot_enabled():
        if answer_style == "recommendation":
            answer_style = "deep_research"
        for sq in retrieval_plan:
            sq["preferred_tools"] = [
                t for t in (sq.get("preferred_tools") or [])
                if t != "intervention_finder"
            ] or ["knowledge_base_search", "web_search"]

    # `requires_retrieval` controls whether the agent first-turn must
    # call any retrieval tool. Default TRUE (safe — preserves the
    # historical behavior). The planner LLM may set FALSE only on
    # trivial simple_fact / conversational queries that the model can
    # answer directly from parametric knowledge (e.g. "what is 2+3",
    # "what does CMAM stand for"). This breaks the pre-fix behavior
    # where every simple_fact query was forced through a web_search,
    # which on math/definitional queries returned irrelevant pages
    # cited as "sources".
    requires_retrieval = bool(raw.get("requires_retrieval", True))
    # Hard rails: only `simple_fact` and `conversational` are eligible
    # for the no-retrieval shortcut. Any other intent forces TRUE,
    # regardless of what the LLM emitted.
    if intent not in ("simple_fact", "conversational"):
        requires_retrieval = True
    # Feature-flag rollback: when disabled, force TRUE everywhere so
    # the agent first-turn keeps mandating a web_search exactly as it
    # did pre-fix. A single env flip restores the old behavior
    # end-to-end since the agent branches off the normalized plan.
    if not _direct_answer_trivial_enabled():
        requires_retrieval = True

    reason = str(raw.get("reason", "") or "").strip()[:240]

    upload_primary = bool(raw.get("upload_primary", False))
    upload_depth = str(raw.get("upload_depth", "") or "").strip().lower()
    if upload_depth not in ("concise", "detailed"):
        upload_depth = "concise"
    upload_in_domain = bool(raw.get("upload_in_domain", False))

    return {
        "intent": intent,
        "scope_signal": scope_signal,
        "resolved_query": resolved_query,
        "needs_clarification": needs_clarification,
        "clarification_candidates": clarification_candidates,
        "retrieval_plan": retrieval_plan,
        "requires_kb": requires_kb,
        "requires_retrieval": requires_retrieval,
        "upload_primary": upload_primary,
        "upload_depth": upload_depth,
        "upload_in_domain": upload_in_domain,
        "answer_style": answer_style,
        "reason": reason,
    }


def _render_upload_section(uploaded_files: list[dict] | None) -> str:
    """Format the attached-documents block for the planner prompt."""
    if not uploaded_files:
        return "(none)"
    lines: list[str] = []
    for uf in uploaded_files[:5]:
        fname = (uf.get("filename") or "unknown").strip()
        pages = uf.get("num_pages") or 0
        preview = (
            (uf.get("text_preview") or "")
            .strip()
            .replace("\n", " ")
            .replace("\r", " ")
        )[:300]
        line = f"- {fname} ({pages} pages)"
        if preview:
            line += f'\n  preview: "{preview}"'
        lines.append(line)
    return "\n".join(lines)


def run_planner(
    query: str,
    conversation_memory: dict,
    history_text: str = "",
    uploaded_files: list[dict] | None = None,
) -> dict:
    """Return a validated IntentPlan for the current turn.

    Always returns a dict — failures fall back to a safe research plan so
    the graph never crashes on planning.
    """
    t0 = time.time()

    pre = _fast_pre_check(query, uploaded_files)
    if pre is not None:
        elapsed = int((time.time() - t0) * 1000)
        sys.stderr.write(
            f"[planner] fast-path intent={pre['intent']} "
            f"reason=\"{pre['reason']}\" "
            f"uploads={len(uploaded_files or [])} "
            f"elapsed_ms={elapsed}\n"
        )
        sys.stderr.flush()
        return pre

    memory_json = json.dumps(conversation_memory or {}, ensure_ascii=False)
    if len(memory_json) > 3000:
        memory_json = memory_json[:3000] + "..."

    history_section = history_text.strip() if history_text else "(no prior conversation)"
    upload_section = _render_upload_section(uploaded_files)

    prompt = _PLANNER_PROMPT.format(
        query=query,
        memory_json=memory_json,
        history_text=history_section,
        upload_section=upload_section,
    )

    try:
        raw_response = call_nova_pro(
            prompt,
            system_prompt=(
                "You are the intent planner of a multi-turn research agent. "
                "Your output drives retrieval, synthesis, and verification. "
                "Return valid JSON only — no prose, no markdown fences."
            ),
            max_tokens=900,
            temperature=0.0,
        )
        parsed = parse_json_response(raw_response)
        if not isinstance(parsed, dict):
            raise ValueError(
                f"planner returned non-dict: {type(parsed).__name__}"
            )
        plan = _normalize_plan(parsed, query)
        elapsed = int((time.time() - t0) * 1000)
        sys.stderr.write(
            f'[planner] query="{query[:80]}" intent={plan["intent"]} '
            f'scope={plan["scope_signal"]} '
            f'requires_kb={plan["requires_kb"]} '
            f'requires_retrieval={plan.get("requires_retrieval", True)} '
            f'needs_clarify={plan["needs_clarification"]} '
            f'retrieval_plan={len(plan["retrieval_plan"])} '
            f'uploads={len(uploaded_files or [])} '
            f'resolved="{plan["resolved_query"][:80]}" '
            f'elapsed_ms={elapsed}\n'
        )
        sys.stderr.flush()
        return plan
    except Exception as e:
        sys.stderr.write(f"[planner] failed, using research fallback: {e}\n")
        sys.stderr.flush()
        return _safe_research_fallback(query, f"planner error: {e}")


def planner_node(state: Any) -> dict:
    """LangGraph node wrapper. Reads conversation_memory + history_summary
    and produces the IntentPlan. Writes intent_plan AND the legacy fields
    (query_type, resolved_query, requires_kb) so downstream nodes that
    haven't been migrated yet still work.
    """
    query = state.get("query", "") or ""
    memory = state.get("conversation_memory", {}) or {}
    history_text = state.get("history_summary", "") or ""
    uploaded_files = state.get("uploaded_files", []) or []

    plan = run_planner(
        query,
        memory,
        history_text,
        uploaded_files=uploaded_files,
    )

    # Defense-in-depth: even with the prompt rule and the fast-path, the
    # LLM may still misclassify an upload turn. Three failure modes we
    # coerce back to the upload-primary path:
    #
    #   1. intent=clarify when a file is attached (file IS the context).
    #   2. intent=research with upload_primary=false AND a short query
    #      — the LLM wandered off and decided to KB-search a typo'd
    #      short query. Filenames like "PN-AAC-669.txt" will collide
    #      with unrelated KB docs.
    #   3. upload_primary=true but retrieval_plan has no upload_analyzer
    #      step — fix it so the researcher actually reads the file.
    q_word_count = len((query or "").split())
    detail_requested = bool(_DETAIL_REQUEST_RE.search(query or ""))
    coerced_depth = (
        "detailed"
        if (detail_requested or plan.get("upload_depth") == "detailed")
        else "concise"
    )
    if uploaded_files and plan.get("intent") == "clarify":
        sys.stderr.write(
            f"[planner] downgraded clarify -> research because "
            f"{len(uploaded_files)} file(s) attached\n"
        )
        sys.stderr.flush()
        plan = _upload_research_plan(
            query, uploaded_files,
            "clarify-downgrade: attached upload overrides clarification",
            depth=coerced_depth,
        )
    elif (
        uploaded_files
        and plan.get("intent") == "research"
        and not plan.get("upload_primary")
        and q_word_count <= 10
    ):
        sys.stderr.write(
            f"[planner] coerced research -> upload-primary: "
            f"short query ({q_word_count} words) + "
            f"{len(uploaded_files)} file(s) attached, LLM did not set "
            f"upload_primary\n"
        )
        sys.stderr.flush()
        plan = _upload_research_plan(
            query, uploaded_files,
            f"short query ({q_word_count} words) + attached upload — "
            "LLM planner did not flag upload_primary, safety net fired",
            depth=coerced_depth,
        )
    elif (
        uploaded_files
        and plan.get("upload_primary")
        and detail_requested
        and plan.get("upload_depth") != "detailed"
    ):
        # User explicitly asked for depth on an upload but the plan was
        # still concise. Re-plan at detailed depth so KB+web probes fire
        # and the writer routes to the full research path.
        sys.stderr.write(
            "[planner] upgraded upload_depth concise -> detailed because "
            "query contains a detail/elaborate signal\n"
        )
        sys.stderr.flush()
        plan = _upload_research_plan(
            query, uploaded_files,
            "detail request on upload-primary turn — upgrading depth",
            depth="detailed",
        )
    elif uploaded_files and plan.get("upload_primary"):
        # The LLM flagged upload_primary but may have omitted the
        # upload_analyzer step from the retrieval plan. Prepend one.
        rp = plan.get("retrieval_plan") or []
        has_upload_step = any(
            "upload_analyzer" in (sq.get("preferred_tools") or [])
            for sq in rp
        )
        if not has_upload_step:
            filenames = [
                (uf.get("filename") or "").strip()
                for uf in uploaded_files
                if (uf.get("filename") or "").strip()
            ]
            plan["retrieval_plan"] = [
                {
                    "sub_question": (
                        f"Extract and explain the key content of "
                        f"{'each of the ' + str(len(filenames)) + ' uploaded documents' if len(filenames) > 1 else 'the uploaded document'}"
                        f": {', '.join(filenames[:5])}"
                    ),
                    "rationale": (
                        "User attached file(s); read them before any "
                        "KB or web lookup."
                    ),
                    "preferred_tools": ["upload_analyzer"],
                    "must_cover": filenames[:5],
                },
                *rp,
            ]
            sys.stderr.write(
                "[planner] prepended upload_analyzer step because "
                "upload_primary=true but retrieval_plan lacked it\n"
            )
            sys.stderr.flush()

    # Deterministic in-domain overlay: the LLM doesn't reliably set
    # `upload_in_domain`, and many USAID uploads would otherwise miss the
    # KB probe. Compute it ourselves from the preview text and, when true,
    # ensure the plan (a) carries the flag, (b) mandates KB, and (c) has
    # a KB+web sub-question so the agent actually issues those calls.
    if uploaded_files and plan.get("upload_primary"):
        detected_in_domain = _upload_looks_in_domain(uploaded_files)
        if detected_in_domain and not plan.get("upload_in_domain"):
            plan["upload_in_domain"] = True
            sys.stderr.write(
                "[planner] upload_in_domain=True (preview heuristic)\n"
            )
            sys.stderr.flush()
        if plan.get("upload_in_domain"):
            plan["requires_kb"] = True
            rp = plan.get("retrieval_plan") or []
            has_kb_or_web_step = any(
                any(
                    t in ("knowledge_base_search", "web_search")
                    for t in (sq.get("preferred_tools") or [])
                )
                for sq in rp
            )
            if not has_kb_or_web_step:
                rp.append({
                    "sub_question": (
                        "Relevant external context and prior evidence "
                        "on the topic(s) covered by the uploaded "
                        "document(s)"
                    ),
                    "rationale": (
                        "Upload is in-domain; probe KB and web for "
                        "related documents to enrich the answer."
                    ),
                    "preferred_tools": [
                        "knowledge_base_search", "web_search",
                    ],
                    "must_cover": [],
                })
                plan["retrieval_plan"] = rp
                sys.stderr.write(
                    "[planner] appended KB+web sub-question because "
                    "upload_in_domain=True\n"
                )
                sys.stderr.flush()

    outline_hints = [
        sq.get("sub_question", "")
        for sq in plan.get("retrieval_plan") or []
        if sq.get("sub_question")
    ]

    legacy_query_type = plan["intent"]
    if legacy_query_type == "clarify":
        legacy_query_type = "conversational"

    events: list[dict] = []
    if plan["intent"] == "clarify":
        events.append({
            "type": "status",
            "message": "Your follow-up is ambiguous — preparing a clarification.",
        })
    elif plan["scope_signal"] == "reset":
        events.append({
            "type": "status",
            "message": "Recognized scope reset — re-anchoring to the original question.",
        })
    elif plan["needs_clarification"]:
        events.append({
            "type": "status",
            "message": "Preparing a clarification question.",
        })
    else:
        # Happy research path: surface what the planner decided so the user
        # sees progress after the ~3 s Nova call instead of a dead screen.
        plan_sq_count = len(plan.get("retrieval_plan") or [])
        style = (plan.get("answer_style") or "").strip().lower()
        style_label = {
            "proposal": "comprehensive proposal",
            "comprehensive": "comprehensive proposal",
            "deep_dive": "deep dive",
            "case_study": "deep dive",
            "concise": "concise answer",
        }.get(style, "research answer")
        if plan_sq_count:
            events.append({
                "type": "status",
                "message": (
                    f"Planned {plan_sq_count} sub-question"
                    f"{'s' if plan_sq_count != 1 else ''} — "
                    f"targeting a {style_label}."
                ),
            })
        else:
            events.append({
                "type": "status",
                "message": f"Plan ready — targeting a {style_label}.",
            })

    return {
        "intent_plan": plan,
        "retrieval_plan": plan.get("retrieval_plan") or [],
        "query_type": legacy_query_type,
        "resolved_query": plan["resolved_query"],
        "requires_kb": plan["requires_kb"],
        "outline_hints": outline_hints,
        "pending_events": events,
    }


def route_planner(state: Any) -> str:
    """Conditional edge from planner. Returns:
      - "clarify" when the planner flagged the message as ambiguous
      - "agent"   otherwise (retrieval + synthesis as usual)

    Conversational / simple / research all go through the agent path; the
    agent_node is already responsible for the no-tools conversational
    reply and the two-track concise/research splits.
    """
    plan = state.get("intent_plan", {}) or {}
    if plan.get("intent") == "clarify" or plan.get("needs_clarification"):
        return "clarify"
    return "agent"
