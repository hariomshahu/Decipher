"""
MEL Agent: dedicated LangGraph pipeline that fuses USAID KB hybrid retrieval
with the SearXNG `web_search` tool used by Decipher chat, then writes a full
Monitoring, Evaluation and Learning plan section-by-section.

Public entry point is `run_mel_agent` from `stream.py`.
"""

from app.services.mel_agent.stream import run_mel_agent

__all__ = ["run_mel_agent"]
