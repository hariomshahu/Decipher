"""
Gap Node - Grounded Gap Analysis with Evidence Search

This node implements grounded gap analysis:
1. Identify potential gaps based on evaluation questions
2. Search for evidence before confirming gaps
3. Only report gaps that are provably missing
4. Generate recommendations for confirmed gaps

Features:
- Evidence-based gap confirmation
- Multi-source search before reporting
- Confidence scoring for gaps
- Actionable recommendations
"""

import json
import uuid
from typing import Dict, List, Any, Optional
from collections import defaultdict

from ..graph_state import (
    EvidenceGraphState, 
    GapCandidate,
    NarrativeCandidate,
    TraceResult,
    PatternCandidate,
    ProcessingStage,
)


# ==========================================
# NODE FUNCTIONS
# ==========================================

def identify_gaps_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Identify potential gaps based on evaluation questions.
    
    This node analyzes what aspects of EQs might be missing
    from the current evidence, creating candidates for verification.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with gap candidates
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    evaluation_questions = state['evaluation_questions']
    narratives = state['narratives']
    traces = state['traces']
    validated_actors = state.get('validated_actors', [])
    collections = state['collections']
    
    progress_messages = []
    gap_candidates = []
    
    progress_messages.append({
        "type": "gap_analysis_start",
        "evaluation_questions": len(evaluation_questions)
    })
    
    # First, analyze coverage gaps (narratives not appearing where expected)
    coverage_gaps = _analyze_coverage_gaps(narratives, traces, collections)
    gap_candidates.extend(coverage_gaps)
    
    progress_messages.append({
        "type": "coverage_gaps_found",
        "count": len(coverage_gaps)
    })
    
    # Then analyze gaps per evaluation question
    for i, eq in enumerate(evaluation_questions):
        progress_messages.append({
            "type": "analyzing_eq",
            "eq_number": i + 1,
            "eq": eq[:100]
        })
        
        eq_gaps = _analyze_eq_gaps(
            eq=eq,
            eq_number=i + 1,
            narratives=narratives,
            bedrock_runtime=bedrock_runtime
        )
        gap_candidates.extend(eq_gaps)
    
    # Identify actor representation gaps
    actor_gaps = _identify_actor_gaps(
        narratives=narratives,
        validated_actors=validated_actors,
        bedrock_runtime=bedrock_runtime
    )
    gap_candidates.extend(actor_gaps)
    
    progress_messages.append({
        "type": "gap_identification_complete",
        "total_candidates": len(gap_candidates)
    })
    
    return {
        "gap_candidates": gap_candidates,
        "stage": ProcessingStage.ANALYZING_GAPS,
        "progress_messages": progress_messages
    }


def search_evidence_node(
    state: EvidenceGraphState, 
    bedrock_runtime,
    pinecone_index
) -> Dict[str, Any]:
    """
    Search for evidence before confirming gaps.
    
    This node searches the document corpus to verify that
    evidence is truly missing before confirming a gap.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
        pinecone_index: Pinecone index for search
    
    Returns:
        State updates with search results
    """
    TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"
    
    gap_candidates = state['gap_candidates']
    project_id = state['project_id']
    collections = state['collections']
    
    progress_messages = []
    
    progress_messages.append({
        "type": "evidence_search_start",
        "gaps_to_verify": len(gap_candidates)
    })
    
    # Get all namespaces for search
    namespaces = []
    for col in collections:
        collection_id = col.get('collection_id', '')
        namespaces.append(f"{project_id}-{collection_id}")
    
    for i, gap in enumerate(gap_candidates):
        # Generate search terms from gap description
        search_terms = _extract_search_terms(gap.description, bedrock_runtime)
        gap.search_terms_used = search_terms
        
        evidence_snippets = []
        docs_searched = 0
        
        # Search each namespace
        for namespace in namespaces:
            try:
                # Generate embedding for search
                query_text = " ".join(search_terms[:10])
                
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
                embedding = response_body.get('embedding', [])
                
                if embedding and pinecone_index:
                    results = pinecone_index.query(
                        vector=embedding,
                        namespace=namespace,
                        top_k=10,
                        include_metadata=True
                    )
                    
                    docs_searched += len(results.matches)
                    
                    # Check if any results are relevant
                    for match in results.matches:
                        if match.score >= 0.7:
                            text = match.metadata.get('text', '')[:200]
                            evidence_snippets.append(text)
                            
            except Exception as e:
                print(f"Evidence search error: {e}")
        
        gap.search_conducted = True
        gap.documents_searched = docs_searched
        gap.evidence_found = evidence_snippets[:5]  # Keep top 5 snippets
        
        if (i + 1) % 5 == 0:
            progress_messages.append({
                "type": "evidence_search_progress",
                "current": i + 1,
                "total": len(gap_candidates)
            })
    
    progress_messages.append({
        "type": "evidence_search_complete"
    })
    
    return {
        "gap_candidates": gap_candidates,
        "progress_messages": progress_messages
    }


def confirm_gaps_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Confirm gaps based on evidence search results.
    
    This node uses LLM to determine if gaps are real based on
    whether evidence was found during search.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with confirmed gaps
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    gap_candidates = state['gap_candidates']
    
    progress_messages = []
    confirmed_gaps = []
    
    progress_messages.append({
        "type": "gap_confirmation_start",
        "candidates": len(gap_candidates)
    })
    
    for gap in gap_candidates:
        # If no search was conducted, keep as unconfirmed
        if not gap.search_conducted:
            gap.confidence_score = 0.3
            gap.confirmed = False
            continue
        
        # If significant evidence was found, not a real gap
        if len(gap.evidence_found) >= 3:
            gap.confirmed = False
            gap.confidence_score = 0.2
            continue
        
        # If no evidence found, likely a real gap
        if len(gap.evidence_found) == 0:
            gap.confirmed = True
            gap.confidence_score = 0.85
            confirmed_gaps.append(gap)
            continue
        
        # Partial evidence - use LLM to decide
        prompt = f"""Determine if this represents a real gap in evidence.

GAP DESCRIPTION:
{gap.description}

SEARCH TERMS USED:
{json.dumps(gap.search_terms_used)}

EVIDENCE SNIPPETS FOUND:
{json.dumps(gap.evidence_found)}

DOCUMENTS SEARCHED: {gap.documents_searched}

TASK: Is this a REAL gap, or does the evidence found address it?

Return JSON:
{{"is_gap": true/false, "confidence": 0.0-1.0, "reasoning": "explanation"}}

Be conservative - only confirm as gap if evidence is truly insufficient.
Return ONLY valid JSON."""

        try:
            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 500, "temperature": 0.0}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            result = _parse_json_response(text)
            
            if isinstance(result, dict):
                gap.confirmed = result.get('is_gap', False)
                gap.confidence_score = result.get('confidence', 0.5)
                
                if gap.confirmed:
                    confirmed_gaps.append(gap)
            else:
                # Conservative default
                gap.confirmed = False
                gap.confidence_score = 0.4
                
        except Exception as e:
            print(f"Gap confirmation error: {e}")
            gap.confirmed = False
            gap.confidence_score = 0.3
    
    # Update quality metrics
    quality_metrics = state['quality_metrics']
    quality_metrics.total_gaps = len(gap_candidates)
    quality_metrics.confirmed_gaps = len(confirmed_gaps)
    
    progress_messages.append({
        "type": "gap_confirmation_complete",
        "confirmed_count": len(confirmed_gaps),
        "rejected_count": len(gap_candidates) - len(confirmed_gaps)
    })
    
    return {
        "confirmed_gaps": confirmed_gaps,
        "quality_metrics": quality_metrics,
        "progress_messages": progress_messages
    }


def generate_recommendations_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Generate recommendations for confirmed gaps.
    
    This node creates actionable recommendations for addressing
    the confirmed gaps in evidence.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with recommendations
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    confirmed_gaps = state['confirmed_gaps']
    evaluation_questions = state['evaluation_questions']
    
    progress_messages = []
    recommendations = []
    
    if not confirmed_gaps:
        progress_messages.append({
            "type": "no_gaps_for_recommendations"
        })
        return {
            "recommendations": [],
            "stage": ProcessingStage.SYNTHESIZING,
            "progress_messages": progress_messages
        }
    
    progress_messages.append({
        "type": "generating_recommendations",
        "gaps_count": len(confirmed_gaps)
    })
    
    # Prepare gap summaries
    gap_summaries = [
        {
            'type': gap.gap_type,
            'description': gap.description[:150],
            'importance': gap.importance,
            'eq': gap.eq_reference,
            'confidence': gap.confidence_score
        }
        for gap in confirmed_gaps[:15]
    ]
    
    prompt = f"""Generate actionable recommendations to address these confirmed gaps.

GAPS IDENTIFIED:
{json.dumps(gap_summaries, indent=2)}

EVALUATION QUESTIONS:
{json.dumps(list(enumerate(evaluation_questions, 1)), indent=2)}

Generate 5-8 prioritized recommendations that:
1. Address the most critical gaps
2. Are actionable and specific
3. Include potential sources to find missing information

For each recommendation:
- priority: high/medium/low
- title: Brief title (5-10 words)
- description: What to do and why (2-3 sentences)
- addresses_gaps: Which gap types this addresses
- effort: low/medium/high

Return JSON array sorted by priority.
Return ONLY valid JSON, no markdown."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 2000, "temperature": 0.2}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        recommendations = _parse_json_response(text)
        
        if not isinstance(recommendations, list):
            recommendations = []
            
    except Exception as e:
        print(f"Recommendation generation error: {e}")
        recommendations = []
    
    progress_messages.append({
        "type": "recommendations_complete",
        "count": len(recommendations)
    })
    
    return {
        "recommendations": recommendations,
        "stage": ProcessingStage.SYNTHESIZING,
        "progress_messages": progress_messages
    }


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def _analyze_coverage_gaps(
    narratives: List[NarrativeCandidate],
    traces: List[TraceResult],
    collections: List[Dict]
) -> List[GapCandidate]:
    """Analyze where narratives are NOT appearing."""
    
    gaps = []
    
    target_collections = [
        c for c in collections 
        if c.get('collection_type') != 'source'
    ]
    
    if not target_collections:
        return gaps
    
    for narrative in narratives:
        # Find which collections this narrative appears in
        narrative_traces = [t for t in traces if t.narrative_id == narrative.narrative_id]
        traced_collections = set(t.collection_id for t in narrative_traces)
        
        # Find collections where it doesn't appear
        missing_collections = []
        for col in target_collections:
            if col.get('collection_id') not in traced_collections:
                missing_collections.append(col.get('name', col.get('collection_id')))
        
        # If narrative missing from more than half of collections, flag it
        if len(missing_collections) > len(target_collections) / 2:
            gap = GapCandidate(
                gap_id=f"gap-{uuid.uuid4().hex[:8]}",
                gap_type='coverage',
                description=f"Narrative not found in: {', '.join(missing_collections)}. Narrative: {narrative.text[:80]}...",
                importance='important' if len(missing_collections) > len(target_collections) * 0.7 else 'nice_to_have',
                potential_sources=missing_collections,
                eq_reference=''
            )
            gaps.append(gap)
    
    return gaps


def _analyze_eq_gaps(
    eq: str,
    eq_number: int,
    narratives: List[NarrativeCandidate],
    bedrock_runtime
) -> List[GapCandidate]:
    """Analyze gaps relative to an evaluation question."""
    
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    gaps = []
    
    # Extract key aspects from EQ
    prompt = f"""Extract the key aspects/topics that this evaluation question asks about.

EVALUATION QUESTION:
{eq}

Return JSON array of 3-5 specific aspects that would need evidence.
Each aspect should be a specific, searchable topic (not a full sentence).

Example: ["cost effectiveness data", "implementation timeline", "stakeholder perspectives"]

Return ONLY valid JSON array."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 500, "temperature": 0.1}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        aspects = _parse_json_response(text)
        
        if not isinstance(aspects, list):
            aspects = [eq[:100]]
            
    except Exception as e:
        print(f"EQ analysis error: {e}")
        aspects = [eq[:100]]
    
    # Check if each aspect is covered by narratives
    for aspect in aspects[:5]:
        if isinstance(aspect, str):
            matching = _search_narratives_for_aspect(aspect, narratives)
            
            if not matching:
                gap = GapCandidate(
                    gap_id=f"gap-{uuid.uuid4().hex[:8]}",
                    gap_type='evidence',
                    description=f"No evidence found for: {aspect}",
                    importance='important',
                    potential_sources=[],
                    eq_reference=f"EQ{eq_number}"
                )
                gaps.append(gap)
            elif len(matching) < 2:
                gap = GapCandidate(
                    gap_id=f"gap-{uuid.uuid4().hex[:8]}",
                    gap_type='evidence',
                    description=f"Limited evidence for: {aspect} (only {len(matching)} reference found)",
                    importance='nice_to_have',
                    potential_sources=[],
                    eq_reference=f"EQ{eq_number}"
                )
                gaps.append(gap)
    
    return gaps[:5]  # Max 5 gaps per EQ


def _identify_actor_gaps(
    narratives: List[NarrativeCandidate],
    validated_actors: List,
    bedrock_runtime
) -> List[GapCandidate]:
    """Identify important actors that may be underrepresented."""
    
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    gaps = []
    
    # Collect all mentioned actors
    all_actors = set()
    for narrative in narratives:
        all_actors.update(narrative.actors)
    
    # Also include validated actors
    for actor in validated_actors:
        all_actors.add(actor.name)
    
    prompt = f"""Identify important actors who may be underrepresented.

ACTORS CURRENTLY IDENTIFIED: {', '.join(list(all_actors)[:30])}

TASK: Identify 2-3 important actors that are:
1. Likely relevant but not well-represented
2. Expected to have influence but not appearing
3. Important for complete analysis but potentially missing

For each gap, provide:
- type: "actor"
- description: Who is missing and why they matter
- importance: critical/important/nice_to_have
- potential_sources: Types of documents that might include them

Return JSON array (max 3).
Return ONLY valid JSON, no markdown."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 1000, "temperature": 0.2}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        raw_gaps = _parse_json_response(text)
        
        if isinstance(raw_gaps, list):
            for rg in raw_gaps[:3]:
                gap = GapCandidate(
                    gap_id=f"gap-{uuid.uuid4().hex[:8]}",
                    gap_type='actor',
                    description=rg.get('description', ''),
                    importance=rg.get('importance', 'important'),
                    potential_sources=rg.get('potential_sources', []),
                    eq_reference=''
                )
                gaps.append(gap)
                
    except Exception as e:
        print(f"Actor gap identification error: {e}")
    
    return gaps


def _search_narratives_for_aspect(aspect: str, narratives: List[NarrativeCandidate]) -> List[NarrativeCandidate]:
    """Search narratives for content related to an aspect."""
    
    aspect_lower = aspect.lower()
    aspect_words = set(aspect_lower.split())
    
    stopwords = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been',
                'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
                'could', 'should', 'may', 'might', 'must', 'to', 'of', 'in',
                'for', 'on', 'with', 'at', 'by', 'from', 'as', 'and', 'or',
                'but', 'if', 'then', 'that', 'this', 'what', 'how', 'why'}
    
    aspect_keywords = aspect_words - stopwords
    
    matching = []
    for narrative in narratives:
        text_lower = narrative.text.lower()
        themes_lower = [t.lower() for t in narrative.themes]
        
        text_words = set(text_lower.split())
        overlap = len(aspect_keywords & text_words)
        
        theme_match = any(aspect_lower in t or t in aspect_lower for t in themes_lower)
        phrase_match = aspect_lower in text_lower
        
        if phrase_match or theme_match or overlap >= 2:
            matching.append(narrative)
    
    return matching


def _extract_search_terms(description: str, bedrock_runtime) -> List[str]:
    """Extract search terms from gap description."""
    
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    prompt = f"""Extract 5-8 search keywords from this gap description.

DESCRIPTION:
{description}

Return JSON array of keywords that would help find relevant evidence.
Focus on specific, searchable terms.

Return ONLY valid JSON array."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 200, "temperature": 0.1}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        terms = _parse_json_response(text)
        
        if isinstance(terms, list):
            return [str(t) for t in terms[:8]]
            
    except Exception as e:
        print(f"Search term extraction error: {e}")
    
    # Fallback: extract words from description
    words = description.lower().split()
    stopwords = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'for', 'in', 'on', 'to', 'of', 'and', 'or', 'not', 'no'}
    keywords = [w for w in words if w not in stopwords and len(w) > 3]
    return keywords[:8]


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
        return []










