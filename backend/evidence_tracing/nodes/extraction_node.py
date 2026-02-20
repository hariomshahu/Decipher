"""
Extraction Node - Self-Correcting Narrative Extraction

This node implements a feedback-loop extraction process:
1. Extract narratives from documents
2. Verify citations against source text
3. If low confidence, re-extract with specific feedback
4. Consolidate and enrich final narratives

Features:
- Automatic retry with targeted feedback
- Citation verification integration
- Confidence-based filtering
- Parallel document processing
"""

import json
import uuid
from typing import Dict, List, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..graph_state import (
    EvidenceGraphState, 
    NarrativeCandidate, 
    ProcessingStage,
    QualityMetrics
)
from ..citation_verifier import CitationVerifier


# ==========================================
# NODE FUNCTIONS
# ==========================================

def extract_narratives_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Extract narratives from source documents.
    
    This is the main extraction node that processes documents
    and creates initial narrative candidates.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with extracted narratives
    """
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    source_docs = state['source_documents']
    existing_feedback = state.get('extraction_feedback', {})
    config = state['config']
    
    progress_messages = []
    new_narratives = []
    
    progress_messages.append({
        "type": "stage_start",
        "stage": "extraction",
        "message": f"Extracting narratives from {len(source_docs)} documents..."
    })
    
    # Build context from project info
    context_parts = []
    if state['project_description']:
        context_parts.append(f"PROJECT: {state['project_description']}")
    if state['evaluation_questions']:
        context_parts.append(f"EVALUATION QUESTIONS:\n" + "\n".join(
            f"- {eq}" for eq in state['evaluation_questions'][:5]
        ))
    context = "\n\n".join(context_parts)
    
    # Process documents (can be parallelized)
    def process_document(doc):
        doc_narratives = []
        
        if not doc.text:
            return doc_narratives, None
        
        # Check if we have feedback for this document (retry case)
        feedback = existing_feedback.get(doc.doc_id, "")
        attempt = 1
        if feedback:
            attempt = 2  # This is a retry
        
        # Build prompt with feedback if available
        prompt = _build_extraction_prompt(
            doc=doc,
            context=context,
            feedback=feedback,
            attempt=attempt
        )
        
        try:
            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 4000, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            raw_narratives = _parse_json_response(text)
            
            for raw in raw_narratives:
                narrative = NarrativeCandidate(
                    narrative_id=f"nar-{uuid.uuid4().hex[:8]}",
                    source_doc_id=doc.doc_id,
                    source_doc_name=doc.filename,
                    text=raw.get('text', ''),
                    source_quote=raw.get('source_quote', ''),
                    quote_location=raw.get('quote_location', ''),
                    themes=raw.get('themes', []),
                    actors=raw.get('actors', []),
                    policy_areas=raw.get('policy_areas', []),
                    evidence_type=raw.get('evidence_type', ''),
                    traceability_hints=raw.get('traceability_hints', []),
                    extraction_attempt=attempt
                )
                doc_narratives.append(narrative)
            
            progress_msg = {
                "type": "document_processed",
                "document": doc.filename,
                "narratives_found": len(doc_narratives),
                "attempt": attempt
            }
            
            return doc_narratives, progress_msg
            
        except Exception as e:
            error_msg = {
                "type": "extraction_error",
                "document": doc.filename,
                "error": str(e)
            }
            return [], error_msg
    
    # Process documents (in batches for parallel processing)
    batch_size = config.document_batch_size
    
    for i in range(0, len(source_docs), batch_size):
        batch = source_docs[i:i+batch_size]
        
        with ThreadPoolExecutor(max_workers=batch_size) as executor:
            futures = {executor.submit(process_document, doc): doc for doc in batch}
            
            for future in as_completed(futures):
                doc = futures[future]
                try:
                    narratives, msg = future.result()
                    new_narratives.extend(narratives)
                    if msg:
                        progress_messages.append(msg)
                except Exception as e:
                    progress_messages.append({
                        "type": "extraction_error",
                        "document": doc.filename,
                        "error": str(e)
                    })
    
    # Mark documents as processed
    for doc in source_docs:
        doc.processed = True
        doc.extraction_attempts += 1
    
    progress_messages.append({
        "type": "extraction_complete",
        "total_narratives": len(new_narratives),
        "documents_processed": len(source_docs)
    })
    
    return {
        "narratives": new_narratives,
        "source_documents": source_docs,
        "stage": ProcessingStage.VERIFYING,
        "progress_messages": progress_messages
    }


def verify_narratives_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Verify narrative citations against source documents.
    
    This node checks that extracted quotes actually exist in the source
    and calculates confidence scores.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with verified narratives and feedback
    """
    narratives = state['narratives']
    source_docs = state['source_documents']
    config = state['config']
    
    progress_messages = []
    verified_narratives = []
    extraction_feedback = {}
    narratives_to_retry = []
    
    # Build doc text lookup
    doc_texts = {doc.doc_id: doc.text for doc in source_docs}
    for doc in source_docs:
        doc_texts[doc.filename] = doc.text
    
    progress_messages.append({
        "type": "verification_start",
        "total_narratives": len(narratives)
    })
    
    verifier = CitationVerifier(bedrock_runtime)
    
    # Metrics tracking
    verified_count = 0
    high_confidence_count = 0
    low_confidence_count = 0
    
    for i, narrative in enumerate(narratives):
        # Get source document text
        source_text = doc_texts.get(narrative.source_doc_id) or doc_texts.get(narrative.source_doc_name, '')
        
        if source_text:
            result = verifier.verify_narrative(
                narrative_text=narrative.text,
                source_quote=narrative.source_quote,
                source_text=source_text,
                source_doc_name=narrative.source_doc_name
            )
            
            narrative.verified = result.verified
            narrative.verification_status = 'verified' if result.verified else 'unverified'
            narrative.quote_match_score = result.match_score
            narrative.confidence_score = result.confidence_score
            narrative.verification_notes = result.notes
            
            if result.verified:
                verified_count += 1
            
            if result.confidence_score >= 0.8:
                high_confidence_count += 1
            elif result.confidence_score < config.min_confidence_threshold:
                low_confidence_count += 1
                
                # Check if we should retry this narrative
                if narrative.extraction_attempt < config.max_extraction_retries:
                    # Generate feedback for re-extraction
                    feedback = _generate_extraction_feedback(narrative, result)
                    extraction_feedback[narrative.source_doc_id] = feedback
                    narratives_to_retry.append(narrative)
        else:
            narrative.verified = False
            narrative.verification_status = 'unverified'
            narrative.confidence_score = 0.2
            narrative.verification_notes = 'Source document text not available'
            low_confidence_count += 1
        
        verified_narratives.append(narrative)
        
        if (i + 1) % 5 == 0:
            progress_messages.append({
                "type": "verification_progress",
                "current": i + 1,
                "total": len(narratives)
            })
    
    progress_messages.append({
        "type": "verification_complete",
        "verified_count": verified_count,
        "high_confidence": high_confidence_count,
        "low_confidence": low_confidence_count,
        "needs_retry": len(narratives_to_retry)
    })
    
    # Update quality metrics
    quality_metrics = state['quality_metrics']
    quality_metrics.total_narratives = len(verified_narratives)
    quality_metrics.verified_narratives = verified_count
    quality_metrics.high_confidence_narratives = high_confidence_count
    quality_metrics.low_confidence_narratives = low_confidence_count
    
    # Increment retry counter if we have narratives to retry
    # This prevents infinite loops by tracking retry attempts
    if narratives_to_retry:
        quality_metrics.extraction_retries += 1
    
    return {
        "narratives": verified_narratives,
        "narratives_to_retry": narratives_to_retry,
        "extraction_feedback": extraction_feedback,
        "quality_metrics": quality_metrics,
        "progress_messages": progress_messages
    }


def should_retry_extraction(state: EvidenceGraphState) -> str:
    """
    Conditional edge: determine if extraction should be retried.
    
    Returns:
        "retry" if low-confidence narratives need re-extraction
        "continue" to proceed to consolidation
    """
    narratives_to_retry = state.get('narratives_to_retry', [])
    config = state['config']
    quality_metrics = state['quality_metrics']
    
    # Check if we have narratives to retry and haven't exceeded retry limit
    if (len(narratives_to_retry) > 0 and 
        quality_metrics.extraction_retries < config.max_extraction_retries):
        return "retry"
    
    return "continue"


def consolidate_narratives_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Consolidate and deduplicate narratives.
    
    This node merges similar narratives from different documents
    and removes duplicates.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with consolidated narratives
    """
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    narratives = state['narratives']
    config = state['config']
    
    progress_messages = []
    
    # Filter to only high/medium confidence narratives for consolidation
    quality_narratives = [
        n for n in narratives 
        if n.confidence_score >= config.min_confidence_threshold * 0.7
    ]
    
    progress_messages.append({
        "type": "consolidation_start",
        "total_candidates": len(quality_narratives)
    })
    
    if len(quality_narratives) <= 20:
        # Small set, no need to consolidate
        progress_messages.append({
            "type": "consolidation_complete",
            "consolidated_count": len(quality_narratives),
            "method": "passthrough"
        })
        return {
            "narratives": quality_narratives,
            "stage": ProcessingStage.CONSOLIDATING,
            "progress_messages": progress_messages
        }
    
    # Prepare narratives for consolidation
    narratives_data = [
        {
            "id": n.narrative_id,
            "text": n.text,
            "source_quote": n.source_quote,
            "themes": n.themes,
            "source_doc": n.source_doc_name,
            "confidence": n.confidence_score
        }
        for n in quality_narratives
    ]
    
    prompt = f"""You have {len(narratives_data)} candidate narratives from multiple documents.

TASK: Consolidate into distinct, non-overlapping narratives.

CANDIDATES:
{json.dumps(narratives_data, indent=2, default=str)}

INSTRUCTIONS:
1. Identify narratives that express the same core message
2. Merge similar narratives, keeping the one with highest confidence
3. Note which source documents support each narrative
4. Remove near-duplicates
5. Ensure each final narrative is distinct

Return JSON array with consolidated narrative IDs to KEEP:
{{"keep": ["id1", "id2", "id3"], "merge_groups": [{{"primary": "id1", "merged": ["id2", "id3"]}}]}}

Return ONLY valid JSON, no markdown formatting."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 2000, "temperature": 0.1}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        result = _parse_json_response(text)
        
        if isinstance(result, dict):
            keep_ids = set(result.get('keep', []))
            
            # Keep only the narratives in keep_ids
            if keep_ids:
                consolidated = [n for n in quality_narratives if n.narrative_id in keep_ids]
            else:
                consolidated = quality_narratives
        else:
            consolidated = quality_narratives
            
    except Exception as e:
        print(f"Consolidation error: {e}")
        consolidated = quality_narratives
    
    progress_messages.append({
        "type": "consolidation_complete",
        "original_count": len(quality_narratives),
        "consolidated_count": len(consolidated)
    })
    
    return {
        "narratives": consolidated,
        "stage": ProcessingStage.CONSOLIDATING,
        "progress_messages": progress_messages
    }


def enrich_narratives_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Enrich narratives with additional analysis.
    
    This node adds traceability hints, policy areas, and evidence types
    to help with downstream tracing.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with enriched narratives
    """
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"
    
    narratives = state['narratives']
    context = state['project_description']
    
    progress_messages = []
    
    progress_messages.append({
        "type": "enrichment_start",
        "total_narratives": len(narratives)
    })
    
    if not narratives:
        return {
            "stage": ProcessingStage.TRACING,
            "progress_messages": progress_messages
        }
    
    # Prepare narratives for enrichment
    narratives_data = [
        {
            "id": n.narrative_id,
            "text": n.text,
            "source_quote": n.source_quote,
            "themes": n.themes,
            "actors": n.actors
        }
        for n in narratives
    ]
    
    prompt = f"""Enrich these narratives with additional analysis for evidence tracing.

{f"CONTEXT: {context}" if context else ""}

NARRATIVES:
{json.dumps(narratives_data, indent=2, default=str)}

For each narrative, add or improve:
1. actors: All organizations, institutions, and key figures (be comprehensive)
2. policy_areas: Specific policy domains (e.g., "climate finance", "health systems")
3. evidence_type: What kind of evidence (data, case_study, expert_opinion, policy_statement)
4. traceability_hints: 5-10 keywords/phrases to search for when tracing in other documents
5. themes: Refine the themes list (3-5 specific themes)

Return JSON array with enriched narratives:
[{{"id": "...", "actors": [...], "policy_areas": [...], "evidence_type": "...", "traceability_hints": [...], "themes": [...]}}]

Return ONLY valid JSON, no markdown formatting."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 4000, "temperature": 0.2}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        enriched_data = _parse_json_response(text)
        
        # Create lookup by ID
        enrichment_lookup = {e.get('id', ''): e for e in enriched_data if isinstance(e, dict)}
        
        # Apply enrichments to narratives
        for narrative in narratives:
            enrichment = enrichment_lookup.get(narrative.narrative_id, {})
            
            if enrichment.get('actors'):
                narrative.actors = enrichment['actors']
            if enrichment.get('policy_areas'):
                narrative.policy_areas = enrichment['policy_areas']
            if enrichment.get('evidence_type'):
                narrative.evidence_type = enrichment['evidence_type']
            if enrichment.get('traceability_hints'):
                narrative.traceability_hints = enrichment['traceability_hints']
            if enrichment.get('themes'):
                narrative.themes = enrichment['themes']
            
            # Generate embedding for tracing
            try:
                embed_text = narrative.text[:8000]
                body = json.dumps({
                    "inputText": embed_text,
                    "dimensions": 1024,
                    "normalize": True
                })
                
                embed_response = bedrock_runtime.invoke_model(
                    modelId=TITAN_EMBED_MODEL,
                    contentType='application/json',
                    accept='application/json',
                    body=body
                )
                
                response_body = json.loads(embed_response['body'].read())
                narrative.embedding = response_body.get('embedding', [])
            except Exception as e:
                print(f"Embedding error for {narrative.narrative_id}: {e}")
        
    except Exception as e:
        print(f"Enrichment error: {e}")
    
    progress_messages.append({
        "type": "enrichment_complete",
        "enriched_count": len(narratives)
    })
    
    return {
        "narratives": narratives,
        "stage": ProcessingStage.TRACING,
        "progress_messages": progress_messages
    }


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def _build_extraction_prompt(
    doc,
    context: str,
    feedback: str = "",
    attempt: int = 1
) -> str:
    """Build the extraction prompt with optional feedback for retries."""
    
    doc_text = doc.text
    if len(doc_text) > 15000:
        doc_text = doc_text[:15000] + "\n\n[Document truncated...]"
    
    base_prompt = f"""Analyze this document and extract key evidence narratives with MANDATORY citations.

{context}

DOCUMENT ({doc.filename}):
{doc_text}

INSTRUCTIONS:
1. Identify distinct KEY MESSAGES or EVIDENCE NARRATIVES
2. Each narrative should be a self-contained claim, finding, or position
3. Focus on:
   - Policy positions and recommendations
   - Evidence claims with supporting data
   - Key themes and arguments
   - Calls to action or advocacy messages
   - Important findings or conclusions

CRITICAL - For each narrative, you MUST extract:
- text: The core narrative (2-4 sentences, clear and complete)
- source_quote: MANDATORY - Direct quote EXACTLY AS IT APPEARS in the document (copy-paste exact words, 1-3 sentences). This quote MUST exist in the document text above.
- quote_location: Where in the document (e.g., "page 1", "introduction", "section on climate")
- themes: List of 2-4 theme keywords
- actors: Any organizations/entities mentioned

IMPORTANT:
- The source_quote MUST be a VERBATIM copy from the document - do not paraphrase or summarize
- If you cannot find an exact quote to support a narrative, do NOT include that narrative
- Only include narratives where you can point to specific text in the document

Return a JSON array of narratives. Extract up to 15 narratives per document.
Focus on substantive content with verifiable quotes.

Return ONLY valid JSON, no markdown formatting or explanation."""

    if attempt > 1 and feedback:
        feedback_section = f"""

FEEDBACK FROM PREVIOUS ATTEMPT:
{feedback}

Please address this feedback in your extraction. Focus on finding EXACT verbatim quotes that exist in the document."""
        return base_prompt + feedback_section
    
    return base_prompt


def _generate_extraction_feedback(narrative: NarrativeCandidate, verification_result) -> str:
    """Generate feedback for re-extraction based on verification results."""
    
    feedback_parts = []
    
    if verification_result.match_score < 0.5:
        feedback_parts.append(
            f"The quote '{narrative.source_quote[:100]}...' was NOT found in the document. "
            f"Please extract a different narrative with an EXACT verbatim quote that exists in the text."
        )
    elif verification_result.match_score < 0.8:
        feedback_parts.append(
            f"The quote was only partially matched (score: {verification_result.match_score:.2f}). "
            f"Please copy the quote exactly as it appears, without modifications."
        )
    
    if not narrative.source_quote:
        feedback_parts.append(
            "No source_quote was provided. Every narrative MUST have a source_quote field "
            "with verbatim text from the document."
        )
    
    return " ".join(feedback_parts)


def _parse_json_response(text: str) -> List[Dict]:
    """Parse JSON from LLM response, handling markdown formatting."""
    
    # Remove markdown code blocks if present
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]
    
    text = text.strip()
    
    try:
        result = json.loads(text)
        if isinstance(result, list):
            return result
        elif isinstance(result, dict):
            return [result]
        return []
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}")
        return []

