"""
Decipher Agent: ReAct-style LangGraph agent with dynamic tool selection.

The agent acts as an oracle for international development, dynamically
choosing which tools to call (knowledge base search, web search, document
analysis, theory of change, intervention finder, evidence extraction)
in a loop until it has enough information to produce a final answer.
"""

from app.services.decipher_agent.stream import run_decipher_agent

__all__ = ["run_decipher_agent"]
