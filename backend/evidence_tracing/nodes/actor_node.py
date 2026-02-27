"""
Actor Node - Actor Extraction with Validation Feedback

This node implements multi-pass actor extraction with feedback loops:
1. Extract candidate entities from documents
2. Resolve aliases to canonical names
3. Validate entities with LLM
4. If high rejection rate, refine extraction prompt and retry
5. Build actor network

Features:
- Multi-pass validation
- Entity resolution for deduplication
- Feedback-based prompt refinement
- Network graph building
"""

import json
import uuid
import re
from typing import Dict, List, Any, Optional
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..graph_state import (
    EvidenceGraphState, 
    ActorCandidate,
    ProcessingStage,
)
from ..citation_verifier import entity_resolver


# Invalid actor names to filter out
INVALID_ACTORS = {
    'vulnerable populations', 'vulnerable groups', 'marginalized communities',
    'health workers', 'healthcare workers', 'health professionals',
    'health facilities', 'hospitals', 'clinics',
    'member states', 'developed countries', 'developing countries',
    'developing nations', 'least developed countries', 'small island states',
    'private sector', 'civil society', 'local communities', 'communities',
    'gender equality', 'human rights', 'leaving no one behind',
    'development assistance', 'climate finance', 'health budgets',
    'national governments', 'governments', 'policy makers', 'policymakers',
    'women', 'children', 'elderly', 'youth', 'indigenous populations',
    'low-income populations', 'affected populations', 'general public',
    'stakeholders', 'partners', 'donors', 'implementers', 'researchers',
    'workforce', 'staff', 'personnel', 'experts', 'specialists',
    'infrastructure', 'supply chains', 'data systems', 'patients',
}


# ==========================================
# NODE FUNCTIONS
# ==========================================

def extract_actors_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Extract actor candidates from documents.
    
    This node performs initial entity extraction from all documents,
    applying the entity resolution system and basic filtering.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with actor candidates
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    source_docs = state['source_documents']
    target_docs = state['target_documents']
    all_docs = source_docs + target_docs
    actor_feedback = state.get('actor_feedback', '')
    config = state['config']
    
    progress_messages = []
    all_candidates = []
    
    progress_messages.append({
        "type": "actor_extraction_start",
        "total_documents": len(all_docs)
    })
    
    context = state['project_description']
    
    # Process documents
    for i, doc in enumerate(all_docs):
        if not doc.text:
            continue
        
        progress_messages.append({
            "type": "extracting_actors",
            "document": doc.filename,
            "current": i + 1,
            "total": len(all_docs)
        })
        
        # Build prompt with feedback if available
        prompt = _build_extraction_prompt(doc, context, actor_feedback)
        
        try:
            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 3000, "temperature": 0.1}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            raw_entities = _parse_json_response(text)
            
            for entity in raw_entities:
                name = entity.get('name', '')
                
                # Skip invalid/generic actors
                if not _is_valid_actor(name):
                    continue
                
                # Resolve to canonical name
                canonical_id = entity_resolver.resolve(name)
                
                candidate = ActorCandidate(
                    actor_id=canonical_id if canonical_id != name else _normalize_name(name),
                    name=name,
                    actor_type=entity.get('type', 'organization'),
                    aliases=entity.get('aliases', []),
                    roles=entity.get('roles', []) if isinstance(entity.get('roles'), list) else [entity.get('roles', '')] if entity.get('roles') else [],
                    positions=entity.get('positions', []) if isinstance(entity.get('positions'), list) else [],
                    documents=[doc.doc_id],
                    mentions=entity.get('mentions', 1) or 1
                )
                all_candidates.append(candidate)
                
        except Exception as e:
            progress_messages.append({
                "type": "actor_extraction_error",
                "document": doc.filename,
                "error": str(e)
            })
    
    progress_messages.append({
        "type": "actor_extraction_complete",
        "total_candidates": len(all_candidates)
    })
    
    # Update quality metrics
    quality_metrics = state['quality_metrics']
    quality_metrics.total_actors = len(all_candidates)
    
    return {
        "actor_candidates": all_candidates,
        "quality_metrics": quality_metrics,
        "stage": ProcessingStage.MAPPING_ACTORS,
        "progress_messages": progress_messages
    }


def validate_actors_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Validate actor candidates using LLM.
    
    This node performs strict validation to ensure only real,
    specific organizations are kept.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with validated actors
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    candidates = state['actor_candidates']
    config = state['config']
    
    progress_messages = []
    validated_actors = []
    rejected_count = 0
    
    # Deduplicate by actor_id first
    unique_candidates = {}
    for c in candidates:
        if c.actor_id in unique_candidates:
            # Merge
            existing = unique_candidates[c.actor_id]
            existing.documents.extend(c.documents)
            existing.documents = list(set(existing.documents))
            existing.mentions += c.mentions
            existing.roles.extend(c.roles)
            existing.roles = list(set(existing.roles))
        else:
            unique_candidates[c.actor_id] = c
    
    candidates = list(unique_candidates.values())
    
    progress_messages.append({
        "type": "actor_validation_start",
        "unique_candidates": len(candidates)
    })
    
    # Batch validate
    batch_size = 30
    
    for i in range(0, len(candidates), batch_size):
        batch = candidates[i:i+batch_size]
        candidate_names = [c.name for c in batch]
        
        prompt = f"""You are a strict entity validator. Review these candidate entities and determine which ones are REAL, SPECIFIC organizations.

CANDIDATES:
{json.dumps(candidate_names, indent=2)}

VALIDATION RULES:
1. KEEP only:
   - Real, named organizations (WHO, UNICEF, World Bank, Rockefeller Foundation)
   - Specific government bodies (U.S. CDC, Kenya Ministry of Health)
   - Named coalitions or initiatives (G20 Health Working Group, Lancet Countdown)
   - Real research institutions (Johns Hopkins, Harvard School of Public Health)
   - Named individuals with titles (Dr. Tedros Adhanom)

2. REJECT:
   - Generic groups: "health workers", "vulnerable populations", "member states"
   - Concepts/themes: "gender equality", "human rights", "climate change"
   - Abstract categories: "private sector", "civil society", "local communities"
   - Incomplete names: "Secretary-General" (without naming who)
   - Funding types: "development assistance", "climate finance"

Return JSON: {{"valid": ["entity1", "entity2"], "invalid": ["entity3: reason"]}}

Be STRICT - when in doubt, reject. Return ONLY valid JSON."""

        try:
            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 2000, "temperature": 0.0}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            result = _parse_json_response(text)
            
            if isinstance(result, dict):
                valid_names = set(n.lower() for n in result.get('valid', []))
                
                for candidate in batch:
                    if candidate.name.lower() in valid_names:
                        candidate.validated = True
                        validated_actors.append(candidate)
                    else:
                        rejected_count += 1
                        candidate.validated = False
                        # Find rejection reason
                        for invalid in result.get('invalid', []):
                            if isinstance(invalid, str) and candidate.name.lower() in invalid.lower():
                                candidate.rejection_reason = invalid
                                break
            else:
                # Fallback: rule-based filtering
                for candidate in batch:
                    if _is_valid_actor(candidate.name):
                        candidate.validated = True
                        validated_actors.append(candidate)
                    else:
                        rejected_count += 1
                        
        except Exception as e:
            print(f"Validation batch error: {e}")
            # On error, use rule-based filtering
            for candidate in batch:
                if _is_valid_actor(candidate.name):
                    candidate.validated = True
                    validated_actors.append(candidate)
                else:
                    rejected_count += 1
    
    # Update quality metrics
    quality_metrics = state['quality_metrics']
    quality_metrics.validated_actors = len(validated_actors)
    quality_metrics.rejected_actors = rejected_count
    
    progress_messages.append({
        "type": "actor_validation_complete",
        "validated_count": len(validated_actors),
        "rejected_count": rejected_count,
        "rejection_rate": rejected_count / max(len(candidates), 1)
    })
    
    return {
        "validated_actors": validated_actors,
        "quality_metrics": quality_metrics,
        "progress_messages": progress_messages
    }


def should_retry_actor_validation(state: EvidenceGraphState) -> str:
    """
    Conditional edge: determine if actor extraction should be retried.
    
    Returns:
        "retry" if rejection rate is too high
        "continue" to proceed to network building
    """
    quality_metrics = state['quality_metrics']
    config = state['config']
    
    if quality_metrics.total_actors == 0:
        return "continue"
    
    rejection_rate = quality_metrics.rejected_actors / quality_metrics.total_actors
    
    # If more than 50% rejected and we haven't exceeded retry limit
    if (rejection_rate > 0.5 and 
        quality_metrics.actor_validation_retries < config.max_actor_validation_retries):
        return "retry"
    
    return "continue"


def generate_actor_feedback_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Generate feedback for retrying actor extraction.
    
    This node analyzes why actors were rejected and creates
    feedback to improve the next extraction attempt.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with actor feedback
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    quality_metrics = state['quality_metrics']
    actor_candidates = state['actor_candidates']
    
    progress_messages = []
    
    # Find rejected actors
    rejected = [c for c in actor_candidates if not c.validated]
    
    if not rejected:
        return {
            "actor_feedback": "",
            "progress_messages": progress_messages
        }
    
    rejected_names = [c.name for c in rejected[:20]]
    rejection_reasons = [c.rejection_reason for c in rejected[:20] if c.rejection_reason]
    
    progress_messages.append({
        "type": "generating_actor_feedback",
        "rejected_count": len(rejected)
    })
    
    # Generate feedback
    feedback = f"""Previous extraction had high rejection rate.

REJECTED ENTITIES (examples):
{json.dumps(rejected_names, indent=2)}

COMMON ISSUES:
- Generic groups being extracted instead of specific organizations
- Concepts/themes being treated as actors
- Incomplete entity names

INSTRUCTIONS FOR NEXT ATTEMPT:
1. Only extract NAMED, SPECIFIC organizations with proper names
2. Include full organization names (not just acronyms)
3. Do NOT extract generic categories or concepts
4. Focus on organizations that take action or hold positions in the document"""

    # Increment retry counter
    quality_metrics.actor_validation_retries += 1
    
    progress_messages.append({
        "type": "actor_feedback_generated"
    })
    
    return {
        "actor_feedback": feedback,
        "quality_metrics": quality_metrics,
        "actor_candidates": [],  # Clear for re-extraction
        "progress_messages": progress_messages
    }


def build_actor_network_node(state: EvidenceGraphState, bedrock_runtime) -> Dict[str, Any]:
    """
    Build actor relationship network.
    
    This node extracts relationships between validated actors
    and builds a network graph for visualization.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with actor network
    """
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    validated_actors = state['validated_actors']
    source_docs = state['source_documents']
    target_docs = state['target_documents']
    all_docs = source_docs + target_docs
    
    progress_messages = []
    all_relationships = []
    
    progress_messages.append({
        "type": "building_actor_network",
        "actor_count": len(validated_actors)
    })
    
    if len(validated_actors) < 2:
        # Not enough actors for relationships
        network = _build_network_graph(validated_actors, [])
        return {
            "actor_network": network,
            "stage": ProcessingStage.DETECTING_PATTERNS,
            "progress_messages": progress_messages
        }
    
    # Group actors by document
    actors_by_doc = defaultdict(list)
    for actor in validated_actors:
        for doc_id in actor.documents:
            actors_by_doc[doc_id].append(actor)
    
    # Extract relationships from documents with multiple actors
    for doc in all_docs:
        doc_actors = actors_by_doc.get(doc.doc_id, [])
        
        if len(doc_actors) < 2:
            continue
        
        actor_names = [a.name for a in doc_actors[:20]]
        doc_text = doc.text[:8000] if doc.text else ""
        
        if not doc_text:
            continue
        
        prompt = f"""Identify relationships between these actors based on the document.

ACTORS: {', '.join(actor_names)}

DOCUMENT EXCERPT:
{doc_text}

For each relationship found, provide:
- source: Actor name
- target: Actor name
- type: One of [partners_with, funds, opposes, regulates, member_of, leads, supports, advises, collaborates_with]
- description: Brief description
- strength: strong/moderate/weak

Only include relationships explicitly stated or strongly implied.
Return JSON array (max 15 relationships).
Return ONLY valid JSON, no markdown."""

        try:
            response = bedrock_runtime.converse(
                modelId=NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 2000, "temperature": 0.1}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            relationships = _parse_json_response(text)
            
            for rel in relationships:
                rel['source_doc'] = doc.doc_id
                all_relationships.append(rel)
                
        except Exception as e:
            print(f"Relationship extraction error: {e}")
    
    # Consolidate relationships
    consolidated_relationships = _consolidate_relationships(all_relationships)
    
    # Build network graph
    network = _build_network_graph(validated_actors, consolidated_relationships)
    
    progress_messages.append({
        "type": "actor_network_complete",
        "nodes": len(network.get('nodes', [])),
        "edges": len(network.get('edges', []))
    })
    
    return {
        "actor_network": network,
        "stage": ProcessingStage.DETECTING_PATTERNS,
        "progress_messages": progress_messages
    }


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def _build_extraction_prompt(doc, context: str, feedback: str = "") -> str:
    """Build actor extraction prompt with optional feedback."""
    
    doc_text = doc.text[:12000] if doc.text else ""
    
    base_prompt = f"""Extract SPECIFIC, NAMED organizations and institutions from this document.

{f"CONTEXT: {context}" if context else ""}

DOCUMENT ({doc.filename}):
{doc_text}

RULES - Only extract:
1. SPECIFIC NAMED organizations (e.g., "World Health Organization", "Rockefeller Foundation")
2. SPECIFIC government bodies with names (e.g., "Kenya Ministry of Health", "U.S. CDC")
3. SPECIFIC named individuals with titles (e.g., "Dr. Tedros Adhanom, WHO Director-General")

DO NOT extract:
- Generic groups ("vulnerable populations", "health workers", "developed countries")
- Concepts or themes ("gender equality", "human rights", "climate change")
- Abstract categories ("private sector", "civil society", "local communities")
- Funding mechanisms ("development assistance", "climate finance")

For each SPECIFIC entity, provide:
- name: Official/full name
- type: One of [international_org, government_body, ngo, foundation, research_institution, private_company, coalition, individual]
- aliases: Acronyms or alternative names
- roles: [funder, implementer, advocate, regulator, coordinator, researcher, advisor]
- mentions: Count of mentions

Return JSON array. Extract only REAL, NAMED entities (max 20).
Return ONLY valid JSON, no markdown."""

    if feedback:
        return base_prompt + f"\n\nFEEDBACK FROM PREVIOUS ATTEMPT:\n{feedback}"
    
    return base_prompt


def _is_valid_actor(name: str) -> bool:
    """Check if actor name is valid (not generic)."""
    if not name:
        return False
    
    name_lower = name.lower().strip()
    
    if name_lower in INVALID_ACTORS:
        return False
    
    if len(name_lower) < 3:
        return False
    
    common_words = {'the', 'and', 'for', 'with', 'from', 'other', 'all', 'new'}
    if name_lower in common_words:
        return False
    
    return True


def _normalize_name(name: str) -> str:
    """Normalize actor name to create consistent ID."""
    if not name:
        return ""
    
    normalized = name.lower()
    normalized = re.sub(r'[^a-z0-9\s]', '', normalized)
    normalized = re.sub(r'\s+', '_', normalized.strip())
    return normalized[:50]


def _consolidate_relationships(relationships: List[Dict]) -> List[Dict]:
    """Consolidate duplicate relationships."""
    
    consolidated = {}
    
    for rel in relationships:
        source = _normalize_name(rel.get('source', ''))
        target = _normalize_name(rel.get('target', ''))
        rel_type = rel.get('type', '')
        
        key = f"{source}|{target}|{rel_type}"
        
        if key in consolidated:
            existing = consolidated[key]
            if rel.get('source_doc'):
                existing['source_docs'].append(rel['source_doc'])
                existing['source_docs'] = list(set(existing['source_docs']))
            
            # Upgrade strength
            strength_order = {'strong': 3, 'moderate': 2, 'weak': 1}
            if strength_order.get(rel.get('strength', 'moderate'), 2) > \
               strength_order.get(existing.get('strength', 'moderate'), 2):
                existing['strength'] = rel.get('strength')
        else:
            consolidated[key] = {
                'source': rel.get('source', ''),
                'target': rel.get('target', ''),
                'type': rel_type,
                'description': rel.get('description', ''),
                'strength': rel.get('strength', 'moderate'),
                'source_docs': [rel.get('source_doc', '')] if rel.get('source_doc') else []
            }
    
    return list(consolidated.values())


def _build_network_graph(actors: List[ActorCandidate], relationships: List[Dict]) -> Dict:
    """Build network data for visualization."""
    
    nodes = []
    for actor in actors:
        nodes.append({
            'id': actor.actor_id,
            'label': actor.name,
            'type': actor.actor_type,
            'size': min(10 + actor.mentions * 2, 50),
            'documents': len(actor.documents),
            'mentions': actor.mentions
        })
    
    edges = []
    node_ids = {n['id'] for n in nodes}
    
    for i, rel in enumerate(relationships):
        source_id = _normalize_name(rel.get('source', ''))
        target_id = _normalize_name(rel.get('target', ''))
        
        if source_id in node_ids and target_id in node_ids:
            edges.append({
                'id': f"edge-{i}",
                'source': source_id,
                'target': target_id,
                'type': rel.get('type', ''),
                'label': rel.get('type', '').replace('_', ' '),
                'weight': {'strong': 3, 'moderate': 2, 'weak': 1}.get(
                    rel.get('strength', 'moderate'), 2
                )
            })
    
    return {
        'nodes': nodes,
        'edges': edges,
        'stats': {
            'total_nodes': len(nodes),
            'total_edges': len(edges)
        }
    }


def _parse_json_response(text: str):
    """Parse JSON from LLM response."""
    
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
            return result
        return []
    except json.JSONDecodeError:
        return []










