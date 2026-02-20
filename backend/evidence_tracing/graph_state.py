"""
Graph State Definitions for Evidence Tracing LangGraph Pipeline

This module defines the typed state that flows through the LangGraph nodes.
State is shared across all nodes and enables cross-stage feedback loops.
"""

from typing import TypedDict, List, Dict, Optional, Any, Annotated
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import operator


# ==========================================
# ENUMS
# ==========================================

class ProcessingStage(str, Enum):
    """Current processing stage in the pipeline"""
    INITIALIZED = "initialized"
    EXTRACTING = "extracting"
    VERIFYING = "verifying"
    CONSOLIDATING = "consolidating"
    TRACING = "tracing"
    MAPPING_ACTORS = "mapping_actors"
    DETECTING_PATTERNS = "detecting_patterns"
    ANALYZING_GAPS = "analyzing_gaps"
    SYNTHESIZING = "synthesizing"
    COMPLETE = "complete"
    ERROR = "error"


class QualityLevel(str, Enum):
    """Quality assessment levels"""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNVERIFIED = "unverified"


# ==========================================
# DATA CLASSES FOR STATE ITEMS
# ==========================================

@dataclass
class DocumentInfo:
    """Information about a document in the pipeline"""
    doc_id: str
    filename: str
    text: str
    collection_id: str
    collection_name: str
    processed: bool = False
    chunk_count: int = 0
    extraction_attempts: int = 0


@dataclass
class NarrativeCandidate:
    """A candidate narrative extracted from documents"""
    narrative_id: str
    source_doc_id: str
    source_doc_name: str
    text: str
    source_quote: str = ""
    quote_location: str = ""
    themes: List[str] = field(default_factory=list)
    actors: List[str] = field(default_factory=list)
    policy_areas: List[str] = field(default_factory=list)
    evidence_type: str = ""
    traceability_hints: List[str] = field(default_factory=list)
    
    # Verification fields
    verified: bool = False
    verification_status: str = "pending"  # pending, verified, unverified, partial
    confidence_score: float = 0.5
    quote_match_score: float = 0.0
    verification_notes: str = ""
    
    # Extraction tracking
    extraction_attempt: int = 1
    extraction_feedback: str = ""
    
    # Embedding
    embedding: List[float] = field(default_factory=list)


@dataclass 
class TraceResult:
    """Result of tracing a narrative to a target document"""
    trace_id: str
    narrative_id: str
    target_doc_id: str
    target_doc_name: str
    collection_id: str
    collection_name: str
    match_type: str  # exact, paraphrase, theme_reference, indirect, no_match
    match_text: str = ""
    similarity_score: float = 0.0
    context: str = ""
    verification: str = ""
    llm_verified: bool = False


@dataclass
class ActorCandidate:
    """A candidate actor/entity extracted from documents"""
    actor_id: str
    name: str
    actor_type: str
    aliases: List[str] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)
    positions: List[str] = field(default_factory=list)
    documents: List[str] = field(default_factory=list)
    mentions: int = 0
    
    # Validation tracking
    validated: bool = False
    validation_attempt: int = 1
    rejection_reason: str = ""


@dataclass
class GapCandidate:
    """A candidate gap identified in the analysis"""
    gap_id: str
    gap_type: str  # evidence, coverage, actor, perspective, data
    description: str
    importance: str = "important"  # critical, important, nice_to_have
    eq_reference: str = ""
    potential_sources: List[str] = field(default_factory=list)
    
    # Verification tracking
    search_conducted: bool = False
    documents_searched: int = 0
    search_terms_used: List[str] = field(default_factory=list)
    evidence_found: List[str] = field(default_factory=list)
    confidence_score: float = 0.5
    confirmed: bool = False


@dataclass
class PatternCandidate:
    """A candidate pattern detected across documents"""
    pattern_id: str
    pattern_type: str  # consistent, emerging, declining, contested
    theme: str
    description: str
    evidence: List[str] = field(default_factory=list)
    documents: List[str] = field(default_factory=list)
    confidence_score: float = 0.5


@dataclass
class QualityMetrics:
    """Quality metrics for the current analysis"""
    total_narratives: int = 0
    verified_narratives: int = 0
    high_confidence_narratives: int = 0
    low_confidence_narratives: int = 0
    
    total_actors: int = 0
    validated_actors: int = 0
    rejected_actors: int = 0
    
    total_traces: int = 0
    exact_matches: int = 0
    paraphrase_matches: int = 0
    
    total_gaps: int = 0
    confirmed_gaps: int = 0
    
    extraction_retries: int = 0
    trace_retries: int = 0
    actor_validation_retries: int = 0


@dataclass
class ProcessingConfig:
    """Configuration for the processing pipeline"""
    # Thresholds
    min_confidence_threshold: float = 0.7
    exact_match_threshold: float = 0.92
    paraphrase_threshold: float = 0.82
    theme_reference_threshold: float = 0.72
    
    # Retry limits
    max_extraction_retries: int = 2
    max_trace_retries: int = 2
    max_actor_validation_retries: int = 2
    
    # Batch sizes for parallel processing
    document_batch_size: int = 3
    trace_batch_size: int = 5
    
    # Adaptive settings
    adaptive_thresholds: bool = True
    corpus_profile: Dict[str, Any] = field(default_factory=dict)


# ==========================================
# REDUCER FUNCTIONS
# ==========================================

def add_to_list(current: List, new: List) -> List:
    """Reducer to append items to a list (for progress_messages)"""
    return current + new


def replace_list(current: List, new: List) -> List:
    """
    Reducer that replaces the list instead of appending.
    Used for narratives, traces, actors where updates should replace, not append.
    """
    # If new list is provided, use it (replacement)
    # This prevents duplication when nodes return updated versions
    return new if new is not None else current


def merge_dict(current: Dict, new: Dict) -> Dict:
    """Reducer to merge dictionaries"""
    result = current.copy()
    result.update(new)
    return result


def update_metrics(current: QualityMetrics, update: Dict) -> QualityMetrics:
    """Reducer to update quality metrics"""
    for key, value in update.items():
        if hasattr(current, key):
            setattr(current, key, value)
    return current


# ==========================================
# MAIN GRAPH STATE
# ==========================================

class EvidenceGraphState(TypedDict):
    """
    Main state that flows through the LangGraph pipeline.
    
    All nodes can read from and write to this state.
    Reducers handle concurrent updates to list/dict fields.
    """
    
    # Project context
    project_id: str
    project_name: str
    project_description: str
    evaluation_questions: List[str]
    
    # Processing stage
    stage: ProcessingStage
    error_message: Optional[str]
    
    # Documents
    source_documents: List[DocumentInfo]
    target_documents: List[DocumentInfo]
    collections: List[Dict[str, Any]]
    
    # Narratives - use replace_list to prevent duplication during verify/consolidate
    narratives: Annotated[List[NarrativeCandidate], replace_list]
    narratives_to_retry: List[NarrativeCandidate]
    
    # Traces - use replace_list to prevent duplication during verify
    traces: Annotated[List[TraceResult], replace_list]
    trace_matrix: Dict[str, Dict[str, Any]]
    
    # Actors - use replace_list to allow clearing on retry
    actor_candidates: Annotated[List[ActorCandidate], replace_list]
    validated_actors: List[ActorCandidate]
    actor_network: Dict[str, Any]
    
    # Patterns - use replace_list for consistency
    patterns: Annotated[List[PatternCandidate], replace_list]
    
    # Gaps - use replace_list as they get updated during search
    gap_candidates: Annotated[List[GapCandidate], replace_list]
    confirmed_gaps: List[GapCandidate]
    
    # Quality tracking
    quality_metrics: QualityMetrics
    
    # Configuration
    config: ProcessingConfig
    
    # Feedback for retry loops
    extraction_feedback: Dict[str, str]  # doc_id -> feedback
    trace_feedback: Dict[str, Dict[str, Any]]  # narrative_id -> {"expanded_terms": [...]}
    actor_feedback: str  # global feedback for actor extraction
    
    # Progress tracking (for SSE streaming)
    progress_messages: Annotated[List[Dict[str, Any]], add_to_list]
    
    # Final outputs
    summary: Optional[str]
    recommendations: List[Dict[str, Any]]


# ==========================================
# STATE INITIALIZATION
# ==========================================

def create_initial_state(
    project_id: str,
    project_name: str = "",
    project_description: str = "",
    evaluation_questions: List[str] = None,
    source_documents: List[Dict] = None,
    target_documents: List[Dict] = None,
    collections: List[Dict] = None,
    config: ProcessingConfig = None
) -> EvidenceGraphState:
    """
    Create the initial state for a new evidence tracing run.
    
    Args:
        project_id: Unique project identifier
        project_name: Human-readable project name
        project_description: Project description/context
        evaluation_questions: List of EQs to analyze against
        source_documents: Source documents (key messages)
        target_documents: Target documents to trace against
        collections: Collection metadata
        config: Processing configuration
    
    Returns:
        Initialized EvidenceGraphState
    """
    # Convert document dicts to DocumentInfo objects
    source_docs = []
    if source_documents:
        for doc in source_documents:
            source_docs.append(DocumentInfo(
                doc_id=doc.get('doc_id', ''),
                filename=doc.get('filename', ''),
                text=doc.get('text', ''),
                collection_id=doc.get('collection_id', ''),
                collection_name=doc.get('collection_name', 'Source'),
                chunk_count=doc.get('chunks', 0)
            ))
    
    target_docs = []
    if target_documents:
        for doc in target_documents:
            target_docs.append(DocumentInfo(
                doc_id=doc.get('doc_id', ''),
                filename=doc.get('filename', ''),
                text=doc.get('text', ''),
                collection_id=doc.get('collection_id', ''),
                collection_name=doc.get('collection_name', ''),
                chunk_count=doc.get('chunks', 0)
            ))
    
    return EvidenceGraphState(
        # Project context
        project_id=project_id,
        project_name=project_name or "",
        project_description=project_description or "",
        evaluation_questions=evaluation_questions or [],
        
        # Processing stage
        stage=ProcessingStage.INITIALIZED,
        error_message=None,
        
        # Documents
        source_documents=source_docs,
        target_documents=target_docs,
        collections=collections or [],
        
        # Narratives
        narratives=[],
        narratives_to_retry=[],
        
        # Traces
        traces=[],
        trace_matrix={},
        
        # Actors
        actor_candidates=[],
        validated_actors=[],
        actor_network={},
        
        # Patterns
        patterns=[],
        
        # Gaps
        gap_candidates=[],
        confirmed_gaps=[],
        
        # Quality tracking
        quality_metrics=QualityMetrics(),
        
        # Configuration
        config=config or ProcessingConfig(),
        
        # Feedback
        extraction_feedback={},
        trace_feedback={},
        actor_feedback="",
        
        # Progress
        progress_messages=[],
        
        # Outputs
        summary=None,
        recommendations=[]
    )


# ==========================================
# STATE UTILITIES
# ==========================================

def get_low_confidence_narratives(state: EvidenceGraphState) -> List[NarrativeCandidate]:
    """Get narratives that need retry due to low confidence"""
    threshold = state['config'].min_confidence_threshold
    max_retries = state['config'].max_extraction_retries
    
    return [
        n for n in state['narratives']
        if n.confidence_score < threshold and n.extraction_attempt < max_retries
    ]


def get_untraceable_narratives(state: EvidenceGraphState) -> List[NarrativeCandidate]:
    """Get narratives that have zero traces and need expanded search"""
    traced_ids = {t.narrative_id for t in state['traces']}
    
    return [
        n for n in state['narratives']
        if n.narrative_id not in traced_ids or 
           all(t.match_type == 'no_match' for t in state['traces'] if t.narrative_id == n.narrative_id)
    ]


def calculate_quality_score(state: EvidenceGraphState) -> float:
    """Calculate overall quality score for the analysis"""
    metrics = state['quality_metrics']
    
    if metrics.total_narratives == 0:
        return 0.0
    
    # Weight different factors
    verification_rate = metrics.verified_narratives / max(metrics.total_narratives, 1)
    high_confidence_rate = metrics.high_confidence_narratives / max(metrics.total_narratives, 1)
    actor_validation_rate = metrics.validated_actors / max(metrics.total_actors, 1) if metrics.total_actors > 0 else 0
    
    # Weighted average
    score = (
        verification_rate * 0.4 +
        high_confidence_rate * 0.3 +
        actor_validation_rate * 0.3
    )
    
    return min(1.0, max(0.0, score))


def should_retry_extraction(state: EvidenceGraphState) -> bool:
    """Determine if extraction should be retried"""
    low_confidence = get_low_confidence_narratives(state)
    return len(low_confidence) > 0


def should_retry_tracing(state: EvidenceGraphState) -> bool:
    """Determine if tracing should be retried with expanded terms"""
    untraceable = get_untraceable_narratives(state)
    max_retries = state['config'].max_trace_retries
    
    # Check if we've already retried too many times
    # (would need to track this in state, simplified here)
    return len(untraceable) > len(state['narratives']) * 0.3


def should_retry_actor_validation(state: EvidenceGraphState) -> bool:
    """Determine if actor extraction should be retried"""
    metrics = state['quality_metrics']
    max_retries = state['config'].max_actor_validation_retries
    
    rejection_rate = metrics.rejected_actors / max(metrics.total_actors, 1)
    return rejection_rate > 0.5 and metrics.actor_validation_retries < max_retries

