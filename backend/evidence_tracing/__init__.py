"""
Evidence Tracing & Landscape Analysis Module

A specialized tool for:
1. Evidence Narrative Tracing - Track how key messages appear across documents
2. Landscape Analysis - Map actors, patterns, themes, and policy evolution
3. Gap Identification - Identify missing elements based on evaluation questions

Features:
- Citation verification for accuracy
- Confidence scoring for all outputs
- Entity resolution to prevent duplicates
- Grounded gap analysis

Designed for analyzing multilateral fora documents (G20, COP, WHA, etc.)
"""

from .api import register_evidence_routes
from .citation_verifier import CitationVerifier, EntityResolver, entity_resolver

__all__ = ['register_evidence_routes', 'CitationVerifier', 'EntityResolver', 'entity_resolver']

