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


class DecipherAgentState(TypedDict, total=False):
    # --- Inputs (set once in prepare) ---
    query: str
    history: list[dict]
    uploaded_files: list[dict]
    history_summary: str
    exclude_citations: bool
    extended_thinking: bool

    # --- Agent loop ---
    messages: Annotated[list[dict], operator.add]
    tool_calls_log: Annotated[list[ToolCallRecord], operator.add]
    iteration: Annotated[int, replace_value]

    # --- Accumulated context from tools ---
    retrieved_chunks: Annotated[list[dict], replace_value]
    sources: Annotated[list[dict], replace_value]
    web_results: Annotated[list[dict], replace_value]
    evidence: Annotated[list[dict], replace_value]

    # --- Final output ---
    answer: Annotated[str, replace_value]
    followup_questions: Annotated[list[str], replace_value]

    # --- SSE event queue (drained by stream.py after each node) ---
    pending_events: Annotated[list[dict], operator.add]
