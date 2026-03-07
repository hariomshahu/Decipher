"""
Query classification, follow-up detection, and query expansion.
"""

from __future__ import annotations

import re
import sys

from app.services.llm import call_nova_pro
from app.services.history import manage_conversation_history

CITATION_EXCLUSION_PHRASES = [
    "do not include citations", "don't include citations", "no citations",
    "without citations", "exclude citations", "omit citations",
    "do not cite", "don't cite", "no cite", "without citing",
    "no references", "without references", "exclude references",
]

NATURAL_TEXT_PHRASES = [
    "make it read more natural", "more natural", "read naturally", "flow better",
    "less bullet", "too bullet", "not so bullet", "more flowing", "more narrative",
]

FOLLOW_UP_INDICATORS = [
    "it", "its", "they", "them", "this", "that", "the program",
    "the report", "the project", "key impact", "achievements", "results",
    "outcomes", "what was", "what were", "tell me more", "explain",
    "how does", "what is", "what are",
]

MORE_PHRASES = [
    "tell me about more", "show me more", "what else", "any other",
    "additional", "more programs", "more information", "more details",
    "other programs", "can you tell me about more", "are there more", "list more",
]

COUNTRIES = [
    "kenya", "tanzania", "uganda", "ethiopia", "ghana", "nigeria",
    "south africa", "mozambique", "zambia", "malawi", "rwanda",
    "burundi", "somalia", "sudan",
]


def detect_citation_exclusion(
    query: str, history: list[dict]
) -> tuple[bool, str]:
    """Return (exclude_citations, cleaned_query)."""
    ql = query.lower()

    exclude_current = any(p in ql for p in CITATION_EXCLUSION_PHRASES)

    exclude_history = False
    for msg in history:
        if msg.get("role") == "user":
            mc = msg.get("content", "").lower()
            if any(p in mc for p in CITATION_EXCLUSION_PHRASES):
                exclude_history = True
                break

    natural = any(p in ql for p in NATURAL_TEXT_PHRASES)
    exclude = exclude_current or exclude_history or natural

    cleaned = query
    if exclude_current:
        for phrase in CITATION_EXCLUSION_PHRASES:
            cleaned = re.sub(re.escape(phrase), "", cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.strip() or query

    return exclude, cleaned


def classify_query(query: str, history: list[dict]) -> str:
    """Classify into CONVERSATIONAL / GENERAL_KNOWLEDGE / DOCUMENT_SPECIFIC."""
    recent_msgs, _, history_context = manage_conversation_history(
        history, max_recent=3, max_tokens=500
    )
    ctx = f"{history_context}\n\n" if history_context else ""

    prompt = f"""{ctx}Classify this user query into one of these categories:
1. CONVERSATIONAL: Greetings, small talk, thanks, confirmations, asking what the assistant can help with (e.g., "hi", "thanks", "ok", "great", "what can you help with?", "what do you know?")
2. GENERAL_KNOWLEDGE: Abstract conceptual questions not requiring specific documents (e.g., "what is renewable energy?", "how does solar power work?", "what is democracy?")
3. DOCUMENT_SPECIFIC: Questions about specific programs, projects, countries, regions, reports, evaluations, or data. This includes:
   - Questions about specific topics in specific regions (e.g., "development efforts in Africa", "education in Kenya")
   - Questions about programs, projects, or initiatives (e.g., "USAID programs", "child survival programs")
   - Questions asking for information about specific subjects (e.g., "tell me about X", "what are the Y in Z")

User Query: {query}

IMPORTANT CLASSIFICATION RULES:
- Questions about "development efforts", "programs", "projects", "initiatives", "reports" in specific regions/countries = DOCUMENT_SPECIFIC
- Questions asking "tell me about X" where X is a specific topic/region/program = DOCUMENT_SPECIFIC
- **CRITICAL**: If there is conversation history and the query is a follow-up with pronouns (it, its, they, them, this, that) or phrases like "tell me more", "explain more":
  - Check the conversation history above to see if the previous conversation was about GENERAL_KNOWLEDGE topics (like "what is machine learning", "explain data preprocessing", "how does X work", etc.)
  - If the previous conversation was about general knowledge/conceptual topics, classify as GENERAL_KNOWLEDGE
  - If the previous conversation was about specific USAID programs/projects/reports, classify as DOCUMENT_SPECIFIC
- Only abstract conceptual questions without specific context AND no conversation history = GENERAL_KNOWLEDGE

Return only one word: CONVERSATIONAL, GENERAL_KNOWLEDGE, or DOCUMENT_SPECIFIC"""

    classification = call_nova_pro(
        prompt,
        system_prompt="You are a query classifier. Return only one word.",
        max_tokens=10,
        temperature=0.1,
    ).strip().upper()

    if "CONVERSATIONAL" in classification:
        return "CONVERSATIONAL"
    if "GENERAL_KNOWLEDGE" in classification:
        return "GENERAL_KNOWLEDGE"
    return "DOCUMENT_SPECIFIC"


def detect_asking_for_more(query: str) -> bool:
    return any(p in query.lower() for p in MORE_PHRASES)


def get_previously_shown_sources(history: list[dict]) -> set[str]:
    shown: set[str] = set()
    for msg in history[-5:]:
        if msg.get("role") == "assistant" and "sources" in msg:
            for src in msg.get("sources", []):
                if src.get("s3_key"):
                    shown.add(src["s3_key"])
                elif src.get("title"):
                    shown.add(src["title"])
    return shown


def is_follow_up_query(query: str, history: list[dict]) -> bool:
    if not history:
        return False
    ql = query.lower()
    if any(w in ql for w in FOLLOW_UP_INDICATORS):
        return True
    _, _, check_history = manage_conversation_history(history, max_recent=3, max_tokens=500)
    if check_history and len(check_history) > 50:
        history_lower = check_history.lower()
        query_words = set(ql.split())
        history_words = set(history_lower.split())
        if len(query_words.intersection(history_words)) > 0 or "explain" in ql:
            return True
    return False


def expand_query_with_history(
    query: str,
    history: list[dict],
    max_recent: int = 5,
    max_tokens: int = 1200,
) -> str:
    _, _, expansion_history = manage_conversation_history(
        history, max_recent=max_recent, max_tokens=max_tokens
    )
    prompt = f"""{expansion_history}

Current query: {query}

The current query appears to be a follow-up question. Based on the previous conversation, expand it to be specific and clear.
Examples:
- "what was the key impact?" -> "what was the key impact of [topic from previous conversation]"
- "tell me about its achievements" -> "tell me about [program/report name] achievements"
- "what were the results?" -> "what were the results of [project from conversation]"

Return only the expanded query without explanation:"""

    try:
        expanded = call_nova_pro(
            prompt,
            system_prompt=(
                "You are a query expander. Based on conversation history, "
                "expand the query to be specific. Return only the expanded query, nothing else."
            ),
            max_tokens=150,
            temperature=0.2,
        ).strip()
        if len(expanded) < 10 or expanded.lower() == query.lower() or len(expanded) > 200:
            return query
        sys.stderr.write(f"Query expanded: '{query}' -> '{expanded}'\n")
        sys.stderr.flush()
        return expanded
    except Exception as e:
        sys.stderr.write(f"Error expanding query: {e}\n")
        sys.stderr.flush()
        return query


def expand_general_knowledge_query(query: str, history: list[dict]) -> str:
    """For GENERAL_KNOWLEDGE, check if follow-up and expand with broader context."""
    if not history:
        return query

    _, _, expansion_history = manage_conversation_history(
        history, max_recent=8, max_tokens=1500
    )

    follow_up_check_prompt = f"""{expansion_history}

Current query: {query}

Is this query a follow-up question that refers to topics discussed in the previous conversation?
- If the query asks about something mentioned in the conversation history (like "explain X" where X was mentioned before), it's a follow-up
- If the query asks to "explain in more detail" or "explain X in detail", check if X was mentioned earlier in the conversation (not just the last message)
- If the query is completely new and unrelated to the conversation, it's not a follow-up

Return only: FOLLOW_UP or NOT_FOLLOW_UP"""

    try:
        check = call_nova_pro(
            follow_up_check_prompt,
            system_prompt="You are a conversation analyzer. Determine if a query is a follow-up. Return only FOLLOW_UP or NOT_FOLLOW_UP.",
            max_tokens=20,
            temperature=0.1,
        ).strip().upper()

        if "FOLLOW_UP" not in check:
            return query

        expansion_prompt = f"""{expansion_history}

Current query: {query}

This is a follow-up question. Analyze the ENTIRE conversation history to understand what the user is asking about.

IMPORTANT:
- If the query says "explain X in detail" or "explain X in more detail", check if X was mentioned earlier in the conversation (not just the last message)
- For example, if the conversation was about "machine learning" -> "algorithm selection" -> "explain real world application in detail", the user likely wants "real world application of machine learning" (the main topic), not "real world application of algorithm selection" (the last subtopic)
- Look for the MAIN TOPIC or BROADER CONTEXT from earlier in the conversation, not just the immediate previous message

Return only the expanded query without explanation:"""

        expanded = call_nova_pro(
            expansion_prompt,
            system_prompt=(
                "You are a query expander. Analyze the ENTIRE conversation history to "
                "understand the broader context. When a user asks to 'explain X in detail', "
                "check if X refers to the main topic from earlier in the conversation, not "
                "just the last subtopic. Return only the expanded query."
            ),
            max_tokens=200,
            temperature=0.2,
        ).strip()

        if len(expanded) < 10 or expanded.lower() == query.lower() or len(expanded) > 250:
            return query
        sys.stderr.write(f"General knowledge query expanded: '{query}' -> '{expanded}'\n")
        sys.stderr.flush()
        return expanded
    except Exception as e:
        sys.stderr.write(f"Error checking/expanding general knowledge query: {e}\n")
        sys.stderr.flush()
        return query


def extract_geographic_context(query: str, history: list[dict]) -> str:
    for msg in history[-3:]:
        if msg.get("role") == "user":
            msg_text = msg.get("content", "").lower()
            for country in COUNTRIES:
                if country in msg_text:
                    return country
    ql = query.lower()
    for country in COUNTRIES:
        if country in ql:
            return country
    return ""
