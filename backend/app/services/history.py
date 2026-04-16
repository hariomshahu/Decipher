"""
Conversation history management: sliding window + progressive summarization.
"""

from __future__ import annotations

import sys

from app.config import settings
from app.services.llm import call_nova_pro, estimate_tokens


def summarize_conversation_history(
    history_messages: list[dict],
    max_summary_tokens: int = 400,
) -> str:
    if not history_messages:
        return ""

    conversation_text = "\n".join(
        f"{msg.get('role', 'user').upper()}: {msg.get('content', '')}"
        for msg in history_messages
    )

    if len(conversation_text) < 500:
        return f"Earlier discussion: {conversation_text[:400]}..."

    summary_prompt = f"""Summarize this conversation history following these guidelines:

1. **Preserve Key Information**:
   - Main topics and subjects discussed
   - Important entities (people, places, organizations, concepts)
   - Key decisions, conclusions, or agreements
   - User preferences or stated requirements

2. **Maintain Context**:
   - Preserve the flow of the conversation
   - Keep track of what was asked and what was answered
   - Note any follow-up questions or clarifications

3. **Be Concise but Comprehensive**:
   - Focus on information that would be needed for future context
   - Remove redundant or repetitive information
   - Keep the summary under {max_summary_tokens} tokens

Conversation History:
{conversation_text}

Provide a clear, structured summary that preserves essential context:"""

    try:
        summary = call_nova_pro(
            summary_prompt,
            system_prompt=(
                "You are an expert conversation summarizer. Your task is to create "
                "concise, comprehensive summaries that preserve:\n"
                "- Key topics and main subjects\n"
                "- Important entities (names, places, concepts, technical terms)\n"
                "- Decisions, conclusions, and agreements\n"
                "- User preferences and requirements\n"
                "- Context needed for future conversations\n\n"
                "Be thorough but concise. Focus on information that would be essential "
                "for maintaining conversation context."
            ),
            max_tokens=max_summary_tokens,
            temperature=0.2,
        )
        return summary.strip()
    except Exception as e:
        sys.stderr.write(f"Error summarizing history: {e}\n")
        sys.stderr.flush()
        truncated = conversation_text[:800] if len(conversation_text) > 800 else conversation_text
        return f"Previous conversation (truncated): {truncated}..."


def _format_history_message(m: dict) -> str:
    """Format a single history message, including source metadata if present."""
    role = m.get("role", "user").upper()
    content = m.get("content", "")
    line = f"{role}: {content}"

    sources = m.get("sources", [])
    if sources and role == "ASSISTANT":
        src_lines = []
        for s in sources:
            title = s.get("title", s.get("doc_title", ""))
            s3_key = s.get("s3_key", "")
            url = s.get("url", "")
            sid = s.get("id", "")
            parts = [f"[{sid}]" if sid else ""]
            if title:
                parts.append(title)
            if s3_key:
                parts.append(f"(s3_key: {s3_key})")
            elif url:
                parts.append(f"(url: {url})")
            src_lines.append(" ".join(p for p in parts if p))
        if src_lines:
            line += "\n  Sources cited: " + "; ".join(src_lines)
    return line


def manage_conversation_history(
    history: list[dict],
    max_recent: int = 5,
    max_tokens: int | None = None,
) -> tuple[list[dict], str, str]:
    """
    Sliding window with progressive summarization.

    Returns: (recent_messages, summary_text, full_history_text)
    """
    if max_tokens is None:
        max_tokens = settings.max_history_tokens

    if not history:
        return [], "", ""

    filtered = [m for m in history if m.get("role") in ("user", "assistant")]
    if not filtered:
        return [], "", ""

    full_text = "\n".join(_format_history_message(m) for m in filtered)
    estimated = estimate_tokens(full_text)

    if len(filtered) <= max_recent and estimated <= max_tokens:
        return filtered, "", full_text

    recent_messages = filtered[-max_recent:]
    older_messages = filtered[:-max_recent]

    recent_text = "\n".join(_format_history_message(m) for m in recent_messages)

    recent_tokens = estimate_tokens(recent_text)
    available_for_summary = max(0, max_tokens - recent_tokens - 100)

    summary = ""
    if older_messages and available_for_summary > 100:
        max_summary_tokens = min(available_for_summary - 50, 500)
        if max_summary_tokens > 100:
            summary = summarize_conversation_history(
                older_messages, max_summary_tokens=max_summary_tokens
            )

    if summary:
        full_text = (
            f"## Previous Conversation Summary\n\n{summary}\n\n---\n\n"
            f"## Recent Conversation\n\n{recent_text}"
        )
    else:
        full_text = (
            f"## Recent Conversation\n\n{recent_text}\n\n"
            "(Note: Earlier conversation history was truncated due to length)"
        )

    final_tokens = estimate_tokens(full_text)
    if final_tokens > max_tokens:
        if summary:
            summary_tokens = estimate_tokens(summary)
            available_for_recent = max_tokens - summary_tokens - 150
        else:
            available_for_recent = max_tokens - 100

        if available_for_recent > 200:
            max_chars = available_for_recent * 4
            recent_text_trunc = recent_text[-max_chars:] if len(recent_text) > max_chars else recent_text
            label = "## Recent Conversation (truncated)"
            if summary:
                full_text = (
                    f"## Previous Conversation Summary\n\n{summary}\n\n---\n\n"
                    f"{label}\n\n{recent_text_trunc}"
                )
            else:
                full_text = f"{label}\n\n{recent_text_trunc}"

    return recent_messages, summary, full_text
