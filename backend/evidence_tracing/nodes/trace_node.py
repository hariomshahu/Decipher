"""
Trace Node - Adaptive Narrative Tracing

This node implements adaptive tracing with coverage-based retry:
1. Semantic search using narrative embeddings
2. Keyword search using traceability hints
3. Hybrid fusion with Reciprocal Rank Fusion
4. LLM verification of top matches
5. Coverage check and adaptive retry

Features:
- Hybrid semantic + keyword search
- Adaptive threshold adjustment
- Coverage-based retry with expanded terms
- Parallel collection processing
"""

import json
import uuid
from typing import Dict, List, Any, Optional, Tuple
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..graph_state import (
    EvidenceGraphState, 
    NarrativeCandidate,
    TraceResult,
    ProcessingStage,
)


# Match type thresholds
MATCH_THRESHOLDS = {
    'exact': 0.92,
    'paraphrase': 0.82,
    'theme_reference': 0.72,
    'indirect': 0.62,
}


# ==========================================
# NODE FUNCTIONS
# ==========================================

def trace_narratives_node(
    state: EvidenceGraphState, 
    bedrock_runtime,
    pinecone_index
) -> Dict[str, Any]:
    """
    Trace narratives across target document collections.
    
    Uses hybrid search (semantic + keyword) with RRF fusion
    to find where narratives appear in target documents.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
        pinecone_index: Pinecone index for search
    
    Returns:
        State updates with trace results
    """
    TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"
    
    narratives = state['narratives']
    collections = state['collections']
    target_documents = state['target_documents']
    config = state['config']
    trace_feedback = state.get('trace_feedback', {})
    
    progress_messages = []
    all_traces = []
    
    # Filter to target collections (not source)
    target_collections = [
        c for c in collections 
        if c.get('collection_type') != 'source'
    ]
    
    if not target_collections:
        progress_messages.append({
            "type": "trace_skip",
            "message": "No target collections to trace against"
        })
        return {
            "stage": ProcessingStage.MAPPING_ACTORS,
            "progress_messages": progress_messages
        }
    
    progress_messages.append({
        "type": "trace_start",
        "total_narratives": len(narratives),
        "total_collections": len(target_collections)
    })
    
    # Build namespace lookup
    namespaces = []
    for col in target_collections:
        project_id = state['project_id']
        collection_id = col.get('collection_id', '')
        namespaces.append({
            'namespace': f"{project_id}-{collection_id}",
            'collection_id': collection_id,
            'collection_name': col.get('name', collection_id)
        })
    
    # Process narratives in batches for parallel processing
    trace_batch_size = config.trace_batch_size if config else 5
    
    def process_narrative_collection(narrative, ns_info, expanded_terms):
        """Process a single narrative against a single collection."""
        namespace = ns_info['namespace']
        collection_id = ns_info['collection_id']
        collection_name = ns_info['collection_name']
        
        traces = []
        
        # Perform hybrid search
        results = _hybrid_search(
            narrative=narrative,
            namespace=namespace,
            pinecone_index=pinecone_index,
            bedrock_runtime=bedrock_runtime,
            expanded_terms=expanded_terms,
            config=config
        )
        
        # Classify and create trace results
        for result in results[:5]:  # Top 5 per collection
            match_info = _classify_match_score(result, config)
            
            if match_info['match_type'] != 'no_match':
                trace = TraceResult(
                    trace_id=f"trace-{uuid.uuid4().hex[:8]}",
                    narrative_id=narrative.narrative_id,
                    target_doc_id=result.get('doc_id', ''),
                    target_doc_name=result.get('filename', result.get('doc_id', '')),
                    collection_id=collection_id,
                    collection_name=collection_name,
                    match_type=match_info['match_type'],
                    match_text=result.get('text', '')[:500],
                    similarity_score=match_info['score'],
                    context=result.get('context', '')[:300],
                    llm_verified=False
                )
                traces.append(trace)
        
        return traces
    
    # Process narratives with parallel collection search
    for i, narrative in enumerate(narratives):
        # Check for trace feedback (expanded terms from retry)
        expanded_terms = []
        if narrative.narrative_id in trace_feedback:
            expanded_terms = trace_feedback[narrative.narrative_id].get('expanded_terms', [])
        
        progress_messages.append({
            "type": "tracing_narrative",
            "narrative_id": narrative.narrative_id,
            "current": i + 1,
            "total": len(narratives),
            "text_preview": narrative.text[:80] + "..."
        })
        
        # Parallel search across collections
        with ThreadPoolExecutor(max_workers=min(len(namespaces), trace_batch_size)) as executor:
            futures = {
                executor.submit(process_narrative_collection, narrative, ns_info, expanded_terms): ns_info
                for ns_info in namespaces
            }
            
            for future in as_completed(futures):
                try:
                    traces = future.result()
                    all_traces.extend(traces)
                except Exception as e:
                    print(f"Error tracing narrative {narrative.narrative_id}: {e}")
    
    progress_messages.append({
        "type": "trace_search_complete",
        "total_traces": len(all_traces)
    })
    
    return {
        "traces": all_traces,
        "stage": ProcessingStage.TRACING,
        "progress_messages": progress_messages
    }


def verify_traces_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Verify top traces using LLM for accurate classification.
    
    This node uses LLM to verify the match type for high-scoring traces,
    improving accuracy over pure similarity-based classification.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with verified traces
    """
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    traces = state['traces']
    narratives = state['narratives']
    config = state['config']
    
    progress_messages = []
    
    # Build narrative lookup
    narrative_lookup = {n.narrative_id: n for n in narratives}
    
    # Only verify high-scoring traces
    traces_to_verify = [t for t in traces if t.similarity_score >= 0.65]
    
    progress_messages.append({
        "type": "trace_verification_start",
        "total_to_verify": len(traces_to_verify)
    })
    
    verified_traces = []
    
    for i, trace in enumerate(traces):
        if trace in traces_to_verify:
            narrative = narrative_lookup.get(trace.narrative_id)
            
            if narrative:
                verified_result = _llm_verify_match(
                    narrative=narrative,
                    trace=trace,
                    bedrock_runtime=bedrock_runtime
                )
                
                trace.match_type = verified_result['match_type']
                trace.similarity_score = verified_result['score']
                trace.verification = verified_result.get('reasoning', '')
                trace.llm_verified = True
        
        verified_traces.append(trace)
        
        if (i + 1) % 10 == 0:
            progress_messages.append({
                "type": "trace_verification_progress",
                "current": i + 1,
                "total": len(traces)
            })
    
    # Update quality metrics
    quality_metrics = state['quality_metrics']
    quality_metrics.total_traces = len(verified_traces)
    quality_metrics.exact_matches = len([t for t in verified_traces if t.match_type == 'exact'])
    quality_metrics.paraphrase_matches = len([t for t in verified_traces if t.match_type == 'paraphrase'])
    
    progress_messages.append({
        "type": "trace_verification_complete",
        "verified_count": len([t for t in verified_traces if t.llm_verified]),
        "exact_matches": quality_metrics.exact_matches,
        "paraphrase_matches": quality_metrics.paraphrase_matches
    })
    
    return {
        "traces": verified_traces,
        "quality_metrics": quality_metrics,
        "progress_messages": progress_messages
    }


def should_retry_tracing(state: EvidenceGraphState) -> str:
    """
    Conditional edge: determine if tracing should be retried with expanded terms.
    
    Returns:
        "retry" if too many narratives have no traces
        "continue" to proceed to building trace matrix
    """
    narratives = state['narratives']
    traces = state['traces']
    config = state['config']
    quality_metrics = state['quality_metrics']
    
    # Check how many narratives have at least one meaningful trace
    narrative_ids_with_traces = set(
        t.narrative_id for t in traces 
        if t.match_type in ['exact', 'paraphrase', 'theme_reference']
    )
    
    coverage_rate = len(narrative_ids_with_traces) / max(len(narratives), 1)
    
    # If less than 30% of narratives have traces and we haven't retried too much
    if coverage_rate < 0.3 and quality_metrics.trace_retries < config.max_trace_retries:
        return "retry"
    
    return "continue"


def build_trace_matrix_node(state: EvidenceGraphState) -> Dict[str, Any]:
    """
    Build trace matrix showing narrative coverage across collections.
    
    This node creates a summary matrix showing which narratives appear
    in which collections and with what match types.
    
    Args:
        state: Current graph state
    
    Returns:
        State updates with trace matrix
    """
    narratives = state['narratives']
    traces = state['traces']
    collections = state['collections']
    
    progress_messages = []
    
    # Build matrix
    matrix = {}
    
    target_collections = [
        c for c in collections 
        if c.get('collection_type') != 'source'
    ]
    
    for narrative in narratives:
        narrative_traces = [t for t in traces if t.narrative_id == narrative.narrative_id]
        
        matrix[narrative.narrative_id] = {
            'narrative_text': narrative.text[:150] + ('...' if len(narrative.text) > 150 else ''),
            'themes': narrative.themes,
            'total_traces': len(narrative_traces),
            'collections': {}
        }
        
        for col in target_collections:
            col_id = col.get('collection_id', '')
            col_name = col.get('name', col_id)
            
            col_traces = [t for t in narrative_traces if t.collection_id == col_id]
            
            if col_traces:
                strongest = max(col_traces, key=lambda t: t.similarity_score)
                match_types = list(set(t.match_type for t in col_traces))
                
                matrix[narrative.narrative_id]['collections'][col_id] = {
                    'collection_name': col_name,
                    'count': len(col_traces),
                    'strongest_score': strongest.similarity_score,
                    'strongest_match_type': strongest.match_type,
                    'match_types': match_types,
                    'documents': list(set(t.target_doc_name for t in col_traces))
                }
            else:
                matrix[narrative.narrative_id]['collections'][col_id] = {
                    'collection_name': col_name,
                    'count': 0,
                    'strongest_score': 0,
                    'strongest_match_type': None,
                    'match_types': [],
                    'documents': []
                }
    
    progress_messages.append({
        "type": "trace_matrix_complete",
        "narratives_count": len(matrix),
        "collections_count": len(target_collections)
    })
    
    return {
        "trace_matrix": matrix,
        "stage": ProcessingStage.MAPPING_ACTORS,
        "progress_messages": progress_messages
    }


def generate_trace_feedback_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Generate feedback for retrying traces with expanded search terms.
    
    This node identifies narratives with poor coverage and generates
    alternative search terms for retry.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with trace feedback
    """
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    narratives = state['narratives']
    traces = state['traces']
    quality_metrics = state['quality_metrics']
    
    progress_messages = []
    trace_feedback = {}
    
    # Find narratives with no/poor traces
    narrative_ids_with_good_traces = set(
        t.narrative_id for t in traces 
        if t.match_type in ['exact', 'paraphrase']
    )
    
    poor_narratives = [
        n for n in narratives 
        if n.narrative_id not in narrative_ids_with_good_traces
    ]
    
    progress_messages.append({
        "type": "generating_trace_feedback",
        "narratives_needing_expansion": len(poor_narratives)
    })
    
    for narrative in poor_narratives[:10]:  # Limit to top 10
        prompt = f"""This narrative had poor trace coverage in target documents.
        
NARRATIVE:
{narrative.text}

CURRENT TRACEABILITY HINTS:
{json.dumps(narrative.traceability_hints)}

CURRENT THEMES:
{json.dumps(narrative.themes)}

Generate 5-10 ALTERNATIVE search terms/phrases that might help find this narrative in other documents.
Think about:
- Synonyms and alternative phrasings
- Related concepts
- Technical vs lay language variations
- Acronyms and full forms

Return JSON: {{"expanded_terms": ["term1", "term2", ...]}}"""

        try:
            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 500, "temperature": 0.3}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            result = _parse_json_response(text)
            
            if isinstance(result, dict) and result.get('expanded_terms'):
                trace_feedback[narrative.narrative_id] = result
            
        except Exception as e:
            print(f"Error generating trace feedback: {e}")
    
    # Increment retry counter
    quality_metrics.trace_retries += 1
    
    progress_messages.append({
        "type": "trace_feedback_complete",
        "narratives_with_feedback": len(trace_feedback)
    })
    
    return {
        "trace_feedback": trace_feedback,
        "quality_metrics": quality_metrics,
        "progress_messages": progress_messages
    }


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def _hybrid_search(
    narrative: NarrativeCandidate,
    namespace: str,
    pinecone_index,
    bedrock_runtime,
    expanded_terms: List[str] = None,
    config = None,
    top_k: int = 20
) -> List[Dict]:
    """Perform hybrid semantic + keyword search."""
    
    TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"
    
    results = []
    
    # Semantic search using narrative embedding
    if narrative.embedding and pinecone_index:
        try:
            semantic_results = pinecone_index.query(
                vector=narrative.embedding,
                namespace=namespace,
                top_k=top_k,
                include_metadata=True
            )
            
            for m in semantic_results.matches:
                results.append({
                    'doc_id': m.metadata.get('doc_id', m.id),
                    'filename': m.metadata.get('filename', ''),
                    'text': m.metadata.get('text', ''),
                    'context': m.metadata.get('contextual_text', m.metadata.get('text', '')),
                    'score': m.score,
                    'source': 'semantic'
                })
        except Exception as e:
            print(f"Semantic search error: {e}")
    
    # Keyword search using traceability hints
    keywords = narrative.traceability_hints + narrative.themes
    if expanded_terms:
        keywords.extend(expanded_terms)
    
    if keywords and pinecone_index and bedrock_runtime:
        try:
            query_text = " ".join(keywords[:20])
            
            body = json.dumps({
                "inputText": query_text,
                "dimensions": 1024,
                "normalize": True
            })
            
            response = bedrock_runtime.invoke_model(
                modelId=TITAN_EMBED_MODEL,
                contentType='application/json',
                accept='application/json',
                body=body
            )
            
            response_body = json.loads(response['body'].read())
            keyword_embedding = response_body.get('embedding', [])
            
            if keyword_embedding:
                keyword_results = pinecone_index.query(
                    vector=keyword_embedding,
                    namespace=namespace,
                    top_k=top_k,
                    include_metadata=True
                )
                
                for m in keyword_results.matches:
                    # Boost results containing exact keywords
                    text = m.metadata.get('text', '').lower()
                    keyword_hits = sum(1 for kw in keywords if kw.lower() in text)
                    boosted_score = m.score * (1 + 0.1 * min(keyword_hits, 5))
                    
                    results.append({
                        'doc_id': m.metadata.get('doc_id', m.id),
                        'filename': m.metadata.get('filename', ''),
                        'text': m.metadata.get('text', ''),
                        'context': m.metadata.get('contextual_text', m.metadata.get('text', '')),
                        'score': boosted_score,
                        'keyword_hits': keyword_hits,
                        'source': 'keyword'
                    })
        except Exception as e:
            print(f"Keyword search error: {e}")
    
    # Reciprocal Rank Fusion
    fused = _fuse_results(results)
    
    return fused


def _fuse_results(results: List[Dict], k: int = 60) -> List[Dict]:
    """Reciprocal Rank Fusion of search results."""
    
    scores = {}
    data_store = {}
    
    # Group by source and rank
    semantic_results = [r for r in results if r.get('source') == 'semantic']
    keyword_results = [r for r in results if r.get('source') == 'keyword']
    
    # Sort each by score
    semantic_results.sort(key=lambda x: x.get('score', 0), reverse=True)
    keyword_results.sort(key=lambda x: x.get('score', 0), reverse=True)
    
    # Score semantic results
    for rank, r in enumerate(semantic_results):
        key = f"{r['doc_id']}:{hash(r['text'][:100])}"
        scores[key] = scores.get(key, 0) + 1 / (k + rank + 1)
        if key not in data_store:
            data_store[key] = r
    
    # Score keyword results
    for rank, r in enumerate(keyword_results):
        key = f"{r['doc_id']}:{hash(r['text'][:100])}"
        scores[key] = scores.get(key, 0) + 1 / (k + rank + 1)
        if key not in data_store:
            data_store[key] = r
    
    # Sort by fused score
    fused = []
    for key, score in sorted(scores.items(), key=lambda x: -x[1]):
        if key in data_store:
            data = data_store[key].copy()
            data['fused_score'] = score
            fused.append(data)
    
    return fused


def _classify_match_score(result: Dict, config) -> Dict:
    """Classify match type based on score."""
    
    score = result.get('fused_score', result.get('score', 0))
    
    thresholds = {
        'exact': config.exact_match_threshold if config else MATCH_THRESHOLDS['exact'],
        'paraphrase': config.paraphrase_threshold if config else MATCH_THRESHOLDS['paraphrase'],
        'theme_reference': config.theme_reference_threshold if config else MATCH_THRESHOLDS['theme_reference'],
        'indirect': MATCH_THRESHOLDS['indirect']
    }
    
    if score >= thresholds['exact']:
        return {'match_type': 'exact', 'score': score}
    elif score >= thresholds['paraphrase']:
        return {'match_type': 'paraphrase', 'score': score}
    elif score >= thresholds['theme_reference']:
        return {'match_type': 'theme_reference', 'score': score}
    elif score >= thresholds['indirect']:
        return {'match_type': 'indirect', 'score': score}
    else:
        return {'match_type': 'no_match', 'score': score}


def _llm_verify_match(
    narrative: NarrativeCandidate,
    trace: TraceResult,
    bedrock_runtime
) -> Dict:
    """Use LLM to verify and classify match type."""
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    prompt = f"""Analyze if this text passage contains or references the given narrative.

NARRATIVE (the message we're looking for):
{narrative.text}

PASSAGE (from target document):
{trace.match_text}

TASK: Determine how well the passage matches the narrative.

Match Types:
1. exact - The passage states essentially the same message with similar wording
2. paraphrase - The passage expresses the same core idea but in different words
3. theme_reference - The passage discusses related themes but makes different specific claims
4. indirect - The passage tangentially relates or provides background context
5. no_match - The passage is unrelated to the narrative

Consider:
- Does the passage support or echo the narrative's main point?
- Are similar claims, data, or conclusions present?
- Is the passage about the same topic/issue?

Return ONLY a JSON object (no markdown):
{{"match_type": "exact|paraphrase|theme_reference|indirect|no_match", "confidence": 0.0-1.0, "reasoning": "brief explanation"}}"""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 300, "temperature": 0}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        
        # Parse JSON
        if "```" in text:
            text = text.split("```")[1].split("```")[0]
            if text.startswith("json"):
                text = text[4:]
        
        result = json.loads(text)
        
        return {
            'match_type': result.get('match_type', 'no_match'),
            'score': result.get('confidence', trace.similarity_score),
            'reasoning': result.get('reasoning', '')
        }
        
    except Exception as e:
        print(f"LLM verification error: {e}")
        # Fallback to score-based classification
        return _classify_match_score({'score': trace.similarity_score}, None)


def _parse_json_response(text: str):
    """Parse JSON from LLM response."""
    
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]
    
    text = text.strip()
    
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}

