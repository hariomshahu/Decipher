"""
LangGraph Orchestrator for Evidence Tracing

This module defines the main LangGraph that orchestrates the entire
evidence tracing pipeline with:
- Self-correcting narrative extraction
- Adaptive tracing with coverage-based retry
- Actor extraction with validation feedback
- Grounded gap analysis with evidence search

Features:
- State management across all stages
- Conditional routing based on quality metrics
- Feedback loops for self-correction
- Parallel processing where possible
- SSE streaming for progress updates
"""

import json
from typing import Dict, Any, Generator, Optional
from functools import partial

try:
    from langgraph.graph import StateGraph, END
    LANGGRAPH_AVAILABLE = True
except ImportError:
    LANGGRAPH_AVAILABLE = False
    print("Warning: langgraph not installed. Using fallback sequential processing.")

from .graph_state import (
    EvidenceGraphState,
    ProcessingStage,
    create_initial_state,
)

from .nodes.extraction_node import (
    extract_narratives_node,
    verify_narratives_node,
    consolidate_narratives_node,
    enrich_narratives_node,
    should_retry_extraction as check_extraction_retry,  # Returns str "retry"/"continue"
)

from .nodes.trace_node import (
    trace_narratives_node,
    verify_traces_node,
    build_trace_matrix_node,
    generate_trace_feedback_node,
    should_retry_tracing as check_trace_retry,  # Returns str "retry"/"continue"
)

from .nodes.actor_node import (
    extract_actors_node,
    validate_actors_node,
    build_actor_network_node,
    generate_actor_feedback_node,
    should_retry_actor_validation as check_actor_retry,  # Returns str "retry"/"continue"
)

from .nodes.gap_node import (
    identify_gaps_node,
    search_evidence_node,
    confirm_gaps_node,
    generate_recommendations_node,
)

from .nodes.pattern_node import (
    detect_patterns_node,
)


class EvidenceTracingOrchestrator:
    """
    Main orchestrator for the Evidence Tracing pipeline.
    
    Uses LangGraph to coordinate nodes with conditional routing
    and feedback loops for self-correction.
    """
    
    def __init__(self, bedrock_runtime, pinecone_index=None):
        """
        Initialize the orchestrator.
        
        Args:
            bedrock_runtime: AWS Bedrock client for LLM calls
            pinecone_index: Pinecone index for vector search
        """
        self.bedrock = bedrock_runtime
        self.index = pinecone_index
        self.graph = None
        
        if LANGGRAPH_AVAILABLE:
            self.graph = self._build_graph()
    
    def _build_graph(self) -> StateGraph:
        """Build the LangGraph with all nodes and edges."""
        
        # Create graph with state type
        graph = StateGraph(EvidenceGraphState)
        
        # ==========================================
        # ADD NODES
        # ==========================================
        
        # Extraction subgraph
        graph.add_node("extract_narratives", self._wrap_node(extract_narratives_node))
        graph.add_node("verify_narratives", self._wrap_node(verify_narratives_node))
        graph.add_node("consolidate_narratives", self._wrap_node(consolidate_narratives_node))
        graph.add_node("enrich_narratives", self._wrap_node(enrich_narratives_node))
        
        # Tracing subgraph
        graph.add_node("trace_narratives", self._wrap_trace_node(trace_narratives_node))
        graph.add_node("verify_traces", self._wrap_node(verify_traces_node))
        graph.add_node("build_trace_matrix", build_trace_matrix_node)
        graph.add_node("generate_trace_feedback", self._wrap_node(generate_trace_feedback_node))
        
        # Actor subgraph
        graph.add_node("extract_actors", self._wrap_node(extract_actors_node))
        graph.add_node("validate_actors", self._wrap_node(validate_actors_node))
        graph.add_node("generate_actor_feedback", self._wrap_node(generate_actor_feedback_node))
        graph.add_node("build_actor_network", self._wrap_node(build_actor_network_node))
        
        # Pattern detection subgraph
        graph.add_node("detect_patterns", self._wrap_node(detect_patterns_node))
        
        # Gap analysis subgraph
        graph.add_node("identify_gaps", self._wrap_node(identify_gaps_node))
        graph.add_node("search_evidence", self._wrap_evidence_node(search_evidence_node))
        graph.add_node("confirm_gaps", self._wrap_node(confirm_gaps_node))
        graph.add_node("generate_recommendations", self._wrap_node(generate_recommendations_node))
        
        # Synthesis node
        graph.add_node("synthesize", self._synthesize_node)
        
        # ==========================================
        # ADD EDGES
        # ==========================================
        
        # Entry point
        graph.set_entry_point("extract_narratives")
        
        # Extraction flow with retry
        graph.add_edge("extract_narratives", "verify_narratives")
        graph.add_conditional_edges(
            "verify_narratives",
            self._should_retry_extraction,
            {
                "retry": "extract_narratives",
                "continue": "consolidate_narratives"
            }
        )
        graph.add_edge("consolidate_narratives", "enrich_narratives")
        graph.add_edge("enrich_narratives", "trace_narratives")
        
        # Tracing flow with retry
        graph.add_edge("trace_narratives", "verify_traces")
        graph.add_conditional_edges(
            "verify_traces",
            self._should_retry_tracing,
            {
                "retry": "generate_trace_feedback",
                "continue": "build_trace_matrix"
            }
        )
        graph.add_edge("generate_trace_feedback", "trace_narratives")
        graph.add_edge("build_trace_matrix", "extract_actors")
        
        # Actor flow with retry
        graph.add_edge("extract_actors", "validate_actors")
        graph.add_conditional_edges(
            "validate_actors",
            self._should_retry_actors,
            {
                "retry": "generate_actor_feedback",
                "continue": "build_actor_network"
            }
        )
        graph.add_edge("generate_actor_feedback", "extract_actors")
        graph.add_edge("build_actor_network", "detect_patterns")
        
        # Pattern detection flow
        graph.add_edge("detect_patterns", "identify_gaps")
        
        # Gap analysis flow
        graph.add_edge("identify_gaps", "search_evidence")
        graph.add_edge("search_evidence", "confirm_gaps")
        graph.add_edge("confirm_gaps", "generate_recommendations")
        graph.add_edge("generate_recommendations", "synthesize")
        
        # End
        graph.add_edge("synthesize", END)
        
        return graph.compile()
    
    def _wrap_node(self, node_func):
        """Wrap a node function to inject bedrock_runtime."""
        def wrapped(state: EvidenceGraphState) -> Dict[str, Any]:
            return node_func(state, self.bedrock)
        return wrapped
    
    def _wrap_trace_node(self, node_func):
        """Wrap trace node to inject bedrock and pinecone."""
        def wrapped(state: EvidenceGraphState) -> Dict[str, Any]:
            return node_func(state, self.bedrock, self.index)
        return wrapped
    
    def _wrap_evidence_node(self, node_func):
        """Wrap evidence search node to inject bedrock and pinecone."""
        def wrapped(state: EvidenceGraphState) -> Dict[str, Any]:
            return node_func(state, self.bedrock, self.index)
        return wrapped
    
    def _should_retry_extraction(self, state: EvidenceGraphState) -> str:
        """Conditional: should retry extraction?"""
        return check_extraction_retry(state)
    
    def _should_retry_tracing(self, state: EvidenceGraphState) -> str:
        """Conditional: should retry tracing?"""
        return check_trace_retry(state)
    
    def _should_retry_actors(self, state: EvidenceGraphState) -> str:
        """Conditional: should retry actor validation?"""
        return check_actor_retry(state)
    
    def _synthesize_node(self, state: EvidenceGraphState) -> Dict[str, Any]:
        """Final synthesis node."""
        NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
        
        narratives = state['narratives']
        traces = state['traces']
        validated_actors = state.get('validated_actors', [])
        confirmed_gaps = state.get('confirmed_gaps', [])
        recommendations = state.get('recommendations', [])
        quality_metrics = state['quality_metrics']
        
        # Build summary
        summary_parts = []
        
        summary_parts.append(f"## Analysis Summary\n")
        summary_parts.append(f"- **Narratives Extracted**: {quality_metrics.total_narratives}")
        summary_parts.append(f"- **Verified Narratives**: {quality_metrics.verified_narratives}")
        summary_parts.append(f"- **High Confidence**: {quality_metrics.high_confidence_narratives}")
        summary_parts.append(f"- **Total Traces**: {quality_metrics.total_traces}")
        summary_parts.append(f"- **Validated Actors**: {quality_metrics.validated_actors}")
        summary_parts.append(f"- **Confirmed Gaps**: {quality_metrics.confirmed_gaps}")
        
        if recommendations:
            summary_parts.append(f"\n## Top Recommendations")
            for i, rec in enumerate(recommendations[:3], 1):
                title = rec.get('title', 'Recommendation')
                summary_parts.append(f"{i}. {title}")
        
        summary = "\n".join(summary_parts)
        
        return {
            "summary": summary,
            "stage": ProcessingStage.COMPLETE,
            "progress_messages": [{
                "type": "complete",
                "message": "Analysis complete"
            }]
        }
    
    def run(
        self,
        project_id: str,
        project_name: str = "",
        project_description: str = "",
        evaluation_questions: list = None,
        source_documents: list = None,
        target_documents: list = None,
        collections: list = None,
        config: dict = None
    ) -> Generator[Dict[str, Any], None, Dict[str, Any]]:
        """
        Run the evidence tracing pipeline.
        
        Yields progress events and returns final state.
        
        Args:
            project_id: Project identifier
            project_name: Human-readable name
            project_description: Project context
            evaluation_questions: List of EQs
            source_documents: Source docs with key messages
            target_documents: Target docs to trace against
            collections: Collection metadata
            config: Processing configuration
        
        Yields:
            Progress events for SSE streaming
        
        Returns:
            Final analysis results
        """
        # Create initial state
        from .graph_state import ProcessingConfig
        
        processing_config = ProcessingConfig()
        if config:
            for key, value in config.items():
                if hasattr(processing_config, key):
                    setattr(processing_config, key, value)
        
        initial_state = create_initial_state(
            project_id=project_id,
            project_name=project_name,
            project_description=project_description,
            evaluation_questions=evaluation_questions or [],
            source_documents=source_documents or [],
            target_documents=target_documents or [],
            collections=collections or [],
            config=processing_config
        )
        
        yield {
            "type": "start",
            "message": "Starting evidence tracing analysis...",
            "project_id": project_id
        }
        
        if LANGGRAPH_AVAILABLE and self.graph:
            # Run with LangGraph
            yield from self._run_with_langgraph(initial_state)
        else:
            # Fallback to sequential processing
            yield from self._run_sequential(initial_state)
    
    def _run_with_langgraph(self, initial_state: EvidenceGraphState) -> Generator:
        """Run analysis using LangGraph."""
        
        try:
            # Stream execution
            for event in self.graph.stream(initial_state):
                # Extract progress messages from state updates
                for node_name, state_update in event.items():
                    if isinstance(state_update, dict):
                        progress = state_update.get('progress_messages', [])
                        for msg in progress:
                            yield msg
                        
                        # Check stage
                        if state_update.get('stage') == ProcessingStage.COMPLETE:
                            yield {
                                "type": "complete",
                                "summary": state_update.get('summary', ''),
                                "stage": "complete"
                            }
            
            # Get final state
            final_state = self.graph.get_state(initial_state)
            
            yield {
                "type": "final_results",
                "narratives": [n.__dict__ for n in final_state.get('narratives', [])],
                "traces": [t.__dict__ for t in final_state.get('traces', [])],
                "trace_matrix": final_state.get('trace_matrix', {}),
                "actor_network": final_state.get('actor_network', {}),
                "confirmed_gaps": [g.__dict__ for g in final_state.get('confirmed_gaps', [])],
                "recommendations": final_state.get('recommendations', []),
                "quality_metrics": final_state.get('quality_metrics').__dict__ if final_state.get('quality_metrics') else {}
            }
            
        except Exception as e:
            yield {
                "type": "error",
                "error": str(e),
                "stage": "langgraph_execution"
            }
    
    def _run_sequential(self, initial_state: EvidenceGraphState) -> Generator:
        """Fallback sequential processing without LangGraph, with retry logic."""
        
        state = dict(initial_state)
        config = state.get('config')
        max_extraction_retries = config.max_extraction_retries if config else 2
        max_trace_retries = config.max_trace_retries if config else 2
        max_actor_retries = config.max_actor_validation_retries if config else 2
        
        try:
            # ==========================================
            # EXTRACTION PHASE WITH RETRY
            # ==========================================
            extraction_attempt = 0
            while extraction_attempt <= max_extraction_retries:
                extraction_attempt += 1
                
                # 1. Extract narratives
                yield {"type": "stage", "stage": "extraction", "message": f"Extracting narratives (attempt {extraction_attempt})..."}
                result = extract_narratives_node(state, self.bedrock)
                state.update(result)
                for msg in result.get('progress_messages', []):
                    yield msg
                
                # 2. Verify narratives
                yield {"type": "stage", "stage": "verification", "message": "Verifying citations..."}
                result = verify_narratives_node(state, self.bedrock)
                state.update(result)
                for msg in result.get('progress_messages', []):
                    yield msg
                
                # Check if retry needed
                retry_decision = check_extraction_retry(state)
                if retry_decision == "continue" or extraction_attempt > max_extraction_retries:
                    break
                else:
                    yield {"type": "retry", "stage": "extraction", "message": f"Retrying extraction due to low confidence..."}
            
            # 3. Consolidate
            yield {"type": "stage", "stage": "consolidation", "message": "Consolidating narratives..."}
            result = consolidate_narratives_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # 4. Enrich
            yield {"type": "stage", "stage": "enrichment", "message": "Enriching narratives..."}
            result = enrich_narratives_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # ==========================================
            # TRACING PHASE WITH RETRY
            # ==========================================
            if self.index:
                trace_attempt = 0
                while trace_attempt <= max_trace_retries:
                    trace_attempt += 1
                    
                    # 5. Trace narratives
                    yield {"type": "stage", "stage": "tracing", "message": f"Tracing narratives (attempt {trace_attempt})..."}
                    result = trace_narratives_node(state, self.bedrock, self.index)
                    state.update(result)
                    for msg in result.get('progress_messages', []):
                        yield msg
                    
                    # 6. Verify traces
                    yield {"type": "stage", "stage": "trace_verification", "message": "Verifying traces..."}
                    result = verify_traces_node(state, self.bedrock)
                    state.update(result)
                    for msg in result.get('progress_messages', []):
                        yield msg
                    
                    # Check if retry needed
                    retry_decision = check_trace_retry(state)
                    if retry_decision == "continue" or trace_attempt > max_trace_retries:
                        break
                    else:
                        # Generate feedback for next attempt
                        yield {"type": "retry", "stage": "tracing", "message": "Generating expanded search terms..."}
                        result = generate_trace_feedback_node(state, self.bedrock)
                        state.update(result)
                        for msg in result.get('progress_messages', []):
                            yield msg
                
                # 7. Build trace matrix
                result = build_trace_matrix_node(state)
                state.update(result)
                for msg in result.get('progress_messages', []):
                    yield msg
            
            # ==========================================
            # ACTOR PHASE WITH RETRY
            # ==========================================
            actor_attempt = 0
            while actor_attempt <= max_actor_retries:
                actor_attempt += 1
                
                # 8. Extract actors
                yield {"type": "stage", "stage": "actors", "message": f"Extracting actors (attempt {actor_attempt})..."}
                result = extract_actors_node(state, self.bedrock)
                state.update(result)
                for msg in result.get('progress_messages', []):
                    yield msg
                
                # 9. Validate actors
                yield {"type": "stage", "stage": "actor_validation", "message": "Validating actors..."}
                result = validate_actors_node(state, self.bedrock)
                state.update(result)
                for msg in result.get('progress_messages', []):
                    yield msg
                
                # Check if retry needed
                retry_decision = check_actor_retry(state)
                if retry_decision == "continue" or actor_attempt > max_actor_retries:
                    break
                else:
                    # Generate feedback for next attempt
                    yield {"type": "retry", "stage": "actors", "message": "Refining actor extraction criteria..."}
                    result = generate_actor_feedback_node(state, self.bedrock)
                    state.update(result)
                    for msg in result.get('progress_messages', []):
                        yield msg
            
            # 10. Build actor network
            result = build_actor_network_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # ==========================================
            # PATTERN & GAP ANALYSIS (no retry needed)
            # ==========================================
            
            # 11. Detect patterns
            yield {"type": "stage", "stage": "patterns", "message": "Detecting patterns..."}
            result = detect_patterns_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # 12. Identify gaps
            yield {"type": "stage", "stage": "gaps", "message": "Analyzing gaps..."}
            result = identify_gaps_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # 13. Search evidence
            if self.index:
                result = search_evidence_node(state, self.bedrock, self.index)
                state.update(result)
                for msg in result.get('progress_messages', []):
                    yield msg
            
            # 14. Confirm gaps
            result = confirm_gaps_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # 15. Generate recommendations
            result = generate_recommendations_node(state, self.bedrock)
            state.update(result)
            for msg in result.get('progress_messages', []):
                yield msg
            
            # 16. Synthesize
            result = self._synthesize_node(state)
            state.update(result)
            
            yield {
                "type": "complete",
                "summary": state.get('summary', ''),
                "stage": "complete"
            }
            
            # Final results
            yield {
                "type": "final_results",
                "narratives": [n.__dict__ if hasattr(n, '__dict__') else n for n in state.get('narratives', [])],
                "traces": [t.__dict__ if hasattr(t, '__dict__') else t for t in state.get('traces', [])],
                "trace_matrix": state.get('trace_matrix', {}),
                "actor_network": state.get('actor_network', {}),
                "patterns": [p.__dict__ if hasattr(p, '__dict__') else p for p in state.get('patterns', [])],
                "confirmed_gaps": [g.__dict__ if hasattr(g, '__dict__') else g for g in state.get('confirmed_gaps', [])],
                "recommendations": state.get('recommendations', []),
                "quality_metrics": state.get('quality_metrics').__dict__ if hasattr(state.get('quality_metrics'), '__dict__') else {}
            }
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            yield {
                "type": "error",
                "error": str(e),
                "stage": "sequential_execution"
            }


# ==========================================
# CONVENIENCE FUNCTIONS
# ==========================================

def create_orchestrator(bedrock_runtime, pinecone_index=None) -> EvidenceTracingOrchestrator:
    """Factory function to create an orchestrator."""
    return EvidenceTracingOrchestrator(bedrock_runtime, pinecone_index)


def run_full_analysis(
    bedrock_runtime,
    pinecone_index,
    project_id: str,
    source_documents: list,
    target_documents: list = None,
    collections: list = None,
    evaluation_questions: list = None,
    project_description: str = ""
) -> Generator[Dict[str, Any], None, None]:
    """
    Convenience function to run full analysis.
    
    Args:
        bedrock_runtime: AWS Bedrock client
        pinecone_index: Pinecone index
        project_id: Project ID
        source_documents: Source documents
        target_documents: Target documents
        collections: Collection metadata
        evaluation_questions: EQs
        project_description: Context
    
    Yields:
        Progress events and final results
    """
    orchestrator = create_orchestrator(bedrock_runtime, pinecone_index)
    
    yield from orchestrator.run(
        project_id=project_id,
        project_description=project_description,
        evaluation_questions=evaluation_questions,
        source_documents=source_documents,
        target_documents=target_documents,
        collections=collections
    )

