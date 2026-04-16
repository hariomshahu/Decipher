"""
Tool registry for the Decipher Agent.

Each tool is a callable: (input: dict) -> str
"""

from __future__ import annotations

from app.services.decipher_agent.tools.knowledge_search import knowledge_base_search
from app.services.decipher_agent.tools.web_search import web_search
from app.services.decipher_agent.tools.document_fetch import document_deep_read
from app.services.decipher_agent.tools.theory_of_change import theory_of_change
from app.services.decipher_agent.tools.intervention_analysis import intervention_finder
from app.services.decipher_agent.tools.evidence_extraction import evidence_extractor
from app.services.decipher_agent.tools.upload_analyzer import upload_analyzer
from app.services.decipher_agent.tools.web_page_read import web_page_read

TOOL_REGISTRY: dict[str, callable] = {
    "knowledge_base_search": knowledge_base_search,
    "web_search": web_search,
    "document_deep_read": document_deep_read,
    "web_page_read": web_page_read,
    "theory_of_change": theory_of_change,
    "intervention_finder": intervention_finder,
    "evidence_extractor": evidence_extractor,
    "upload_analyzer": upload_analyzer,
}
