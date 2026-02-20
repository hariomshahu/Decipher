"""
Pattern Node - Pattern Detection

This node implements pattern detection across document collections:
1. Group documents by collection
2. Extract themes per group
3. Detect cross-group patterns
4. Analyze language evolution
5. Map patterns to evaluation questions

Features:
- Theme extraction
- Cross-group pattern detection
- Language evolution tracking
- EQ mapping
"""

import json
import uuid
from typing import Dict, List, Any, Optional
from collections import defaultdict

from ..graph_state import (
    EvidenceGraphState, 
    PatternCandidate,
    ProcessingStage,
)


# ==========================================
# NODE FUNCTIONS
# ==========================================

def detect_patterns_node(
    state: EvidenceGraphState, 
    bedrock_runtime
) -> Dict[str, Any]:
    """
    Detect patterns across documents and collections.
    
    This node analyzes themes, identifies patterns, and tracks
    language evolution across the document corpus.
    
    Args:
        state: Current graph state
        bedrock_runtime: AWS Bedrock client
    
    Returns:
        State updates with patterns
    """
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    source_docs = state['source_documents']
    target_docs = state['target_documents']
    collections = state['collections']
    evaluation_questions = state['evaluation_questions']
    context = state['project_description']
    
    progress_messages = []
    all_patterns = []
    
    # Combine all documents
    all_docs = []
    for doc in source_docs:
        all_docs.append({
            'doc_id': doc.doc_id,
            'filename': doc.filename,
            'text': doc.text,
            'collection_id': doc.collection_id,
            'collection_name': doc.collection_name
        })
    for doc in target_docs:
        all_docs.append({
            'doc_id': doc.doc_id,
            'filename': doc.filename,
            'text': doc.text,
            'collection_id': doc.collection_id,
            'collection_name': doc.collection_name
        })
    
    if not all_docs:
        progress_messages.append({
            "type": "pattern_skip",
            "message": "No documents available for pattern detection"
        })
        return {
            "patterns": [],
            "stage": ProcessingStage.ANALYZING_GAPS,
            "progress_messages": progress_messages
        }
    
    progress_messages.append({
        "type": "pattern_detection_start",
        "total_documents": len(all_docs),
        "total_collections": len(collections)
    })
    
    # Group documents by collection
    grouped = _group_documents(all_docs, collections)
    
    progress_messages.append({
        "type": "documents_grouped",
        "groups": list(grouped.keys())
    })
    
    # Extract themes per group
    group_themes = {}
    for group_name, group_docs in grouped.items():
        progress_messages.append({
            "type": "extracting_themes",
            "group": group_name,
            "doc_count": len(group_docs)
        })
        
        themes = _extract_themes(group_docs, context, bedrock_runtime)
        group_themes[group_name] = themes
    
    # Detect cross-group patterns
    progress_messages.append({
        "type": "detecting_patterns",
        "message": "Analyzing cross-group patterns..."
    })
    
    raw_patterns = _detect_cross_group_patterns(group_themes, context, bedrock_runtime)
    
    # Build PatternCandidate objects
    for rp in raw_patterns:
        pattern = PatternCandidate(
            pattern_id=f"pat-{uuid.uuid4().hex[:8]}",
            pattern_type=rp.get('type', 'consistent'),
            theme=rp.get('name', ''),
            description=rp.get('description', ''),
            evidence=rp.get('evidence', []),
            documents=rp.get('groups', []),
            confidence_score=0.7 if rp.get('type') == 'consistent' else 0.5
        )
        all_patterns.append(pattern)
    
    progress_messages.append({
        "type": "pattern_detection_complete",
        "pattern_count": len(all_patterns)
    })
    
    return {
        "patterns": all_patterns,
        "stage": ProcessingStage.ANALYZING_GAPS,
        "progress_messages": progress_messages
    }


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def _group_documents(
    documents: List[Dict], 
    collections: List[Dict]
) -> Dict[str, List[Dict]]:
    """Group documents by collection."""
    
    # Create collection name lookup
    collection_names = {
        c.get('collection_id', ''): c.get('name', c.get('collection_id', ''))
        for c in collections
    }
    
    grouped = defaultdict(list)
    for doc in documents:
        col_id = doc.get('collection_id', 'unknown')
        col_name = collection_names.get(col_id, col_id)
        grouped[col_name].append(doc)
    
    return dict(grouped)


def _extract_themes(
    documents: List[Dict], 
    context: str,
    bedrock_runtime
) -> List[Dict]:
    """Extract themes from a group of documents."""
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    if not documents:
        return []
    
    # Combine document texts (truncated)
    combined_parts = []
    for doc in documents[:10]:  # Limit to 10 docs
        text = doc.get('text', '')[:5000]
        combined_parts.append(f"[{doc.get('filename', 'Document')}]\n{text}")
    
    combined_text = "\n\n---\n\n".join(combined_parts)
    
    prompt = f"""Analyze these documents and identify the key themes.

{f"CONTEXT: {context}" if context else ""}

DOCUMENTS:
{combined_text[:15000]}

For each theme, provide:
- name: Theme name (concise, 3-5 words)
- description: What this theme covers (1-2 sentences)
- prominence: high/medium/low based on how central it is
- keywords: 5-8 key terms associated with this theme
- framing: How the theme is typically framed (positive/negative/neutral/mixed)

Return a JSON array of themes (max 10 most important themes).
Focus on substantive policy themes, not procedural topics.
Return ONLY valid JSON, no markdown formatting."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 3000, "temperature": 0.2}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        return _parse_json_response(text)
        
    except Exception as e:
        print(f"Error extracting themes: {e}")
        return []


def _detect_cross_group_patterns(
    group_themes: Dict[str, List[Dict]],
    context: str,
    bedrock_runtime
) -> List[Dict]:
    """Detect patterns that span multiple groups."""
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    if not group_themes:
        return []
    
    prompt = f"""Analyze theme evolution and patterns across these document groups.

{f"CONTEXT: {context}" if context else ""}

THEMES BY GROUP:
{json.dumps(group_themes, indent=2, default=str)}

Identify patterns in the following categories:

1. CONSISTENT - Themes that appear across multiple groups with similar framing
2. EMERGING - New themes that appear in some groups but not others (potentially growing)
3. DECLINING - Themes that appear less prominent in later/newer groups
4. CONTESTED - Themes with different or opposing framing across groups
5. UNIQUE - Important themes specific to only one group

For each pattern, provide:
- type: consistent/emerging/declining/contested/unique
- name: Pattern name (clear, descriptive)
- description: What the pattern shows (2-3 sentences)
- groups: Which groups it appears in
- significance: Why this matters for the analysis
- evidence: Supporting observations (list of specific examples)

Return a JSON array of patterns (max 15 most significant patterns).
Return ONLY valid JSON, no markdown formatting."""

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 3000, "temperature": 0.2}
        )
        
        text = response['output']['message']['content'][0]['text'].strip()
        return _parse_json_response(text)
        
    except Exception as e:
        print(f"Error detecting cross-group patterns: {e}")
        return []


def _parse_json_response(text: str) -> List[Dict]:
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
            return [result]
        return []
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}")
        return []










