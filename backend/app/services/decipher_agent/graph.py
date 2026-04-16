"""
LangGraph StateGraph construction for the Decipher Agent.

Implements a ReAct loop: prepare -> agent -> [tools -> agent]* -> followups -> END
"""

from __future__ import annotations

import json
import sys

from langgraph.graph import StateGraph, END

from app.services.decipher_agent.state import DecipherAgentState
from app.services.decipher_agent.agent_node import agent_node, route_agent_output
from app.services.decipher_agent.tool_executor import tool_executor_node
from app.services.decipher_agent.prompts import FOLLOWUP_PROMPT_TEMPLATE
from app.services.classification import detect_citation_exclusion
from app.services.history import manage_conversation_history
from app.services.file_processing import fetch_upload_from_s3
from app.services.llm import call_nova_pro, parse_json_response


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

    return {
        "query": cleaned_query if cleaned_query != query else query,
        "history_summary": full_history_text,
        "uploaded_files": hydrated_files if hydrated_files else uploaded_files_raw,
        "exclude_citations": exclude_citations,
        "iteration": 0,
        "messages": [],
        "retrieved_chunks": [],
        "sources": [],
        "web_results": [],
        "evidence": [],
        "pending_events": events,
    }


def followups_node(state: DecipherAgentState) -> dict:
    """Generate follow-up questions from the final answer."""
    answer = state.get("answer", "")
    query = state.get("query", "")

    if not answer or len(answer) < 50:
        return {"followup_questions": [], "pending_events": []}

    prompt = FOLLOWUP_PROMPT_TEMPLATE.replace("__QUERY__", query).replace("__ANSWER__", answer[:3000])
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


_compiled_graph = None


def build_agent_graph():
    """Construct and compile the Decipher Agent StateGraph."""
    graph = StateGraph(DecipherAgentState)

    graph.add_node("prepare", prepare_node)
    graph.add_node("agent", agent_node)
    graph.add_node("execute_tools", tool_executor_node)
    graph.add_node("followups", followups_node)

    graph.set_entry_point("prepare")
    graph.add_edge("prepare", "agent")

    graph.add_conditional_edges("agent", route_agent_output, {
        "tools": "execute_tools",
        "answer": "followups",
    })

    graph.add_edge("execute_tools", "agent")
    graph.add_edge("followups", END)

    return graph.compile()


def get_compiled_graph():
    """Singleton access to the compiled graph."""
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_agent_graph()
    return _compiled_graph
