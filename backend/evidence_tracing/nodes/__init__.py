"""
LangGraph Nodes for Evidence Tracing Pipeline

This package contains the individual processing nodes that make up
the Evidence Tracing agentic pipeline.

Nodes:
- extraction_node: Self-correcting narrative extraction with feedback loops
- trace_node: Adaptive tracing with coverage-based retry
- actor_node: Actor extraction with validation feedback
- pattern_node: Pattern detection across collections
- gap_node: Grounded gap analysis with evidence search
"""

from .extraction_node import (
    extract_narratives_node,
    verify_narratives_node,
    should_retry_extraction,
    consolidate_narratives_node,
    enrich_narratives_node,
)

from .trace_node import (
    trace_narratives_node,
    verify_traces_node,
    should_retry_tracing,
    build_trace_matrix_node,
    generate_trace_feedback_node,
)

from .actor_node import (
    extract_actors_node,
    validate_actors_node,
    should_retry_actor_validation,
    build_actor_network_node,
    generate_actor_feedback_node,
)

from .pattern_node import (
    detect_patterns_node,
)

from .gap_node import (
    identify_gaps_node,
    search_evidence_node,
    confirm_gaps_node,
    generate_recommendations_node,
)

__all__ = [
    # Extraction
    'extract_narratives_node',
    'verify_narratives_node',
    'should_retry_extraction',
    'consolidate_narratives_node',
    'enrich_narratives_node',
    # Tracing
    'trace_narratives_node',
    'verify_traces_node',
    'should_retry_tracing',
    'build_trace_matrix_node',
    'generate_trace_feedback_node',
    # Actors
    'extract_actors_node',
    'validate_actors_node',
    'should_retry_actor_validation',
    'build_actor_network_node',
    'generate_actor_feedback_node',
    # Patterns
    'detect_patterns_node',
    # Gaps
    'identify_gaps_node',
    'search_evidence_node',
    'confirm_gaps_node',
    'generate_recommendations_node',
]

