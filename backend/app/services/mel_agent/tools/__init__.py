"""
Tool registry for the MEL Agent.

We re-use the exact tool implementations the Decipher chat agent uses (same
SearXNG endpoint, same Pinecone hybrid retriever, same evidence extractor) so
the MEL agent inherits any future tool improvements for free.

Each tool is a callable: (tool_input: dict) -> str (JSON-encoded).
"""

from __future__ import annotations

from app.services.decipher_agent.tools.web_search import web_search
from app.services.decipher_agent.tools.web_page_read import web_page_read
from app.services.decipher_agent.tools.knowledge_search import knowledge_base_search
from app.services.decipher_agent.tools.evidence_extraction import evidence_extractor


MEL_TOOL_REGISTRY: dict[str, callable] = {
    "knowledge_base_search": knowledge_base_search,
    "web_search": web_search,
    "web_page_read": web_page_read,
    "evidence_extractor": evidence_extractor,
}


__all__ = ["MEL_TOOL_REGISTRY"]
