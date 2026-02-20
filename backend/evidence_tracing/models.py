"""
Data Models for Evidence Tracing & Landscape Analysis

Defines the core data structures for:
- Projects and document collections
- Narratives and traces
- Actors and relationships
- Patterns and gaps
"""

from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Any
from datetime import datetime
from enum import Enum
import json
import uuid


class CollectionType(str, Enum):
    """Type of document collection"""
    SOURCE = "source"           # Source documents (e.g., RF key messages)
    FORA = "fora"              # Multilateral fora (G20, COP, WHA, etc.)
    COUNTRY = "country"         # Priority country documents
    GENERAL = "general"         # General/other documents


class MatchType(str, Enum):
    """Type of narrative match"""
    EXACT = "exact"                    # Nearly identical wording
    PARAPHRASE = "paraphrase"          # Same meaning, different words
    THEME_REFERENCE = "theme_reference" # References related themes
    INDIRECT = "indirect"              # Tangential reference
    NO_MATCH = "no_match"              # No meaningful connection


class PatternType(str, Enum):
    """Type of detected pattern"""
    CONSISTENT = "consistent"      # Appears across multiple sources
    EMERGING = "emerging"          # New/growing theme
    DECLINING = "declining"        # Fading theme
    CONTESTED = "contested"        # Different framing across sources
    UNIQUE = "unique"              # Specific to one source


class GapType(str, Enum):
    """Type of identified gap"""
    EVIDENCE = "evidence"          # Missing evidence/data
    PERSPECTIVE = "perspective"    # Missing viewpoint
    COVERAGE = "coverage"          # Topic not covered
    ACTOR = "actor"                # Important actor not represented
    DATA = "data"                  # Missing quantitative data


@dataclass
class TrackedDocument:
    """A document within a collection"""
    doc_id: str
    filename: str
    s3_key: str
    content_type: str = "application/pdf"
    page_count: int = 0
    chunk_count: int = 0
    indexed: bool = False
    upload_date: str = field(default_factory=lambda: datetime.now().isoformat())
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'TrackedDocument':
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class DocumentCollection:
    """A collection of related documents"""
    collection_id: str
    project_id: str
    name: str
    collection_type: CollectionType
    category: str = ""                      # e.g., "G20", "COP", "Kenya"
    description: str = ""
    documents: List[TrackedDocument] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['collection_type'] = self.collection_type.value
        d['documents'] = [doc.to_dict() if isinstance(doc, TrackedDocument) else doc for doc in self.documents]
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'DocumentCollection':
        data = data.copy()
        if 'collection_type' in data:
            data['collection_type'] = CollectionType(data['collection_type'])
        if 'documents' in data:
            data['documents'] = [
                TrackedDocument.from_dict(d) if isinstance(d, dict) else d 
                for d in data['documents']
            ]
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class NarrativeTrace:
    """A trace of where a narrative appears in target documents"""
    trace_id: str
    narrative_id: str
    target_doc_id: str
    target_doc_name: str
    collection_id: str
    collection_name: str
    match_type: MatchType
    match_text: str                        # The matching passage
    similarity_score: float
    context: str = ""                      # Surrounding text
    page_number: int = 0
    verification: str = ""                 # LLM reasoning
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['match_type'] = self.match_type.value
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'NarrativeTrace':
        data = data.copy()
        if 'match_type' in data:
            data['match_type'] = MatchType(data['match_type'])
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class VerificationStatus(str, Enum):
    """Verification status for citations"""
    VERIFIED = "verified"              # Quote found in source document
    PARTIAL_MATCH = "partial_match"    # Similar text found
    UNVERIFIED = "unverified"          # Quote not found
    PENDING = "pending"                # Not yet verified


@dataclass
class Narrative:
    """An extracted evidence narrative"""
    narrative_id: str
    source_doc_id: str
    source_doc_name: str
    text: str                              # The narrative content
    source_quote: str = ""                 # Direct quote from document
    quote_location: str = ""               # Page/section reference
    themes: List[str] = field(default_factory=list)
    actors: List[str] = field(default_factory=list)
    policy_areas: List[str] = field(default_factory=list)
    evidence_type: str = ""                # data, case study, expert opinion, etc.
    traceability_hints: List[str] = field(default_factory=list)
    embedding: List[float] = field(default_factory=list)
    confidence: str = "medium"             # high, medium, low
    confidence_score: float = 0.5          # 0.0-1.0 numeric confidence
    verified: bool = False                 # Whether quote was verified in source
    verification_status: str = "pending"   # verified, partial_match, unverified, pending
    quote_match_score: float = 0.0         # 0.0-1.0 how well quote matches source
    verification_notes: str = ""           # Notes about verification
    traces: List[NarrativeTrace] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['traces'] = [t.to_dict() if isinstance(t, NarrativeTrace) else t for t in self.traces]
        # Don't include embedding in serialization (too large)
        d['has_embedding'] = len(self.embedding) > 0
        d['embedding'] = []  # Clear for storage
        # Ensure verification fields are included
        d['verified'] = self.verified
        d['verification_status'] = self.verification_status
        d['confidence_score'] = self.confidence_score
        d['quote_match_score'] = self.quote_match_score
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'Narrative':
        data = data.copy()
        if 'traces' in data:
            data['traces'] = [
                NarrativeTrace.from_dict(t) if isinstance(t, dict) else t 
                for t in data['traces']
            ]
        # Handle missing new fields for backwards compatibility
        if 'confidence_score' not in data:
            data['confidence_score'] = 0.5
        if 'verified' not in data:
            data['verified'] = False
        if 'verification_status' not in data:
            data['verification_status'] = 'pending'
        if 'quote_match_score' not in data:
            data['quote_match_score'] = 0.0
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ActorRelationship:
    """A relationship between two actors"""
    source_actor: str
    target_actor: str
    relationship_type: str                 # partners_with, funds, opposes, etc.
    description: str = ""
    strength: str = "moderate"             # strong, moderate, weak
    source_docs: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'ActorRelationship':
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Actor:
    """A mapped actor/organization/entity"""
    actor_id: str
    name: str
    actor_type: str                        # organization, government_body, ngo, etc.
    aliases: List[str] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)
    positions: List[str] = field(default_factory=list)
    documents: List[str] = field(default_factory=list)
    mentions: int = 0
    relationships: List[ActorRelationship] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['relationships'] = [r.to_dict() if isinstance(r, ActorRelationship) else r for r in self.relationships]
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'Actor':
        data = data.copy()
        if 'relationships' in data:
            data['relationships'] = [
                ActorRelationship.from_dict(r) if isinstance(r, dict) else r 
                for r in data['relationships']
            ]
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Pattern:
    """A detected pattern or theme"""
    pattern_id: str
    name: str
    description: str
    pattern_type: PatternType
    groups: List[str] = field(default_factory=list)      # Which collections it appears in
    occurrences: List[Dict] = field(default_factory=list) # {doc_id, passage, context}
    evolution: List[Dict] = field(default_factory=list)   # Timeline of changes
    significance: str = ""
    eq_relevance: List[str] = field(default_factory=list) # Related evaluation questions
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['pattern_type'] = self.pattern_type.value
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'Pattern':
        data = data.copy()
        if 'pattern_type' in data:
            data['pattern_type'] = PatternType(data['pattern_type'])
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Gap:
    """An identified gap in evidence or coverage"""
    gap_id: str
    gap_type: GapType
    description: str
    importance: str = "important"          # critical, important, nice_to_have
    potential_sources: List[str] = field(default_factory=list)
    eq_reference: str = ""                 # Related evaluation question
    recommendations: List[str] = field(default_factory=list)
    # Verification fields (NEW)
    verified: bool = True                  # Whether this gap was verified through search
    search_conducted: bool = False         # Whether we searched for evidence before reporting gap
    documents_searched: int = 0            # How many documents were searched
    search_terms_used: List[str] = field(default_factory=list)  # What terms we searched for
    confidence_score: float = 0.5          # Confidence that this is a real gap
    evidence_found: List[str] = field(default_factory=list)  # Any partial evidence found
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['gap_type'] = self.gap_type.value
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'Gap':
        data = data.copy()
        if 'gap_type' in data:
            data['gap_type'] = GapType(data['gap_type'])
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class EvidenceProject:
    """A complete evidence tracing project"""
    project_id: str
    name: str
    description: str = ""
    owner_id: str = ""
    evaluation_questions: List[str] = field(default_factory=list)
    source_collection_id: str = ""         # RF key messages collection
    target_collection_ids: List[str] = field(default_factory=list)
    collections: List[DocumentCollection] = field(default_factory=list)
    narratives: List[Narrative] = field(default_factory=list)
    actors: List[Actor] = field(default_factory=list)
    patterns: List[Pattern] = field(default_factory=list)
    gaps: List[Gap] = field(default_factory=list)
    status: str = "active"                 # active, archived
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    
    def to_dict(self) -> Dict:
        d = {
            'project_id': self.project_id,
            'name': self.name,
            'description': self.description,
            'owner_id': self.owner_id,
            'evaluation_questions': self.evaluation_questions,
            'source_collection_id': self.source_collection_id,
            'target_collection_ids': self.target_collection_ids,
            'status': self.status,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
            'collections': [c.to_dict() if isinstance(c, DocumentCollection) else c for c in self.collections],
            'narratives': [n.to_dict() if isinstance(n, Narrative) else n for n in self.narratives],
            'actors': [a.to_dict() if isinstance(a, Actor) else a for a in self.actors],
            'patterns': [p.to_dict() if isinstance(p, Pattern) else p for p in self.patterns],
            'gaps': [g.to_dict() if isinstance(g, Gap) else g for g in self.gaps],
        }
        return d
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'EvidenceProject':
        data = data.copy()
        if 'collections' in data:
            data['collections'] = [
                DocumentCollection.from_dict(c) if isinstance(c, dict) else c 
                for c in data['collections']
            ]
        if 'narratives' in data:
            data['narratives'] = [
                Narrative.from_dict(n) if isinstance(n, dict) else n 
                for n in data['narratives']
            ]
        if 'actors' in data:
            data['actors'] = [
                Actor.from_dict(a) if isinstance(a, dict) else a 
                for a in data['actors']
            ]
        if 'patterns' in data:
            data['patterns'] = [
                Pattern.from_dict(p) if isinstance(p, dict) else p 
                for p in data['patterns']
            ]
        if 'gaps' in data:
            data['gaps'] = [
                Gap.from_dict(g) if isinstance(g, dict) else g 
                for g in data['gaps']
            ]
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


# ==========================================
# UTILITY FUNCTIONS
# ==========================================

def generate_id(prefix: str = "") -> str:
    """Generate a unique ID with optional prefix"""
    uid = str(uuid.uuid4())[:8]
    return f"{prefix}-{uid}" if prefix else uid


def generate_project_id() -> str:
    return generate_id("evp")


def generate_collection_id() -> str:
    return generate_id("col")


def generate_narrative_id() -> str:
    return generate_id("nar")


def generate_trace_id() -> str:
    return generate_id("trc")


def generate_actor_id(name: str) -> str:
    """Generate actor ID from name (normalized)"""
    normalized = name.lower().replace(' ', '_').replace('.', '').replace(',', '')
    return f"act-{normalized[:20]}"


def generate_pattern_id() -> str:
    return generate_id("pat")


def generate_gap_id() -> str:
    return generate_id("gap")

