"""
Pattern Detector
Identifies patterns, themes, and language changes across documents.

Features:
- Theme extraction per document group
- Cross-group pattern detection
- Language evolution tracking
- Evaluation question mapping
"""

import json
from typing import List, Dict, Generator, Optional
from collections import defaultdict

from .models import (
    Pattern, PatternType, generate_pattern_id
)


class PatternDetector:
    """
    Detect patterns and track evolution across documents.
    
    Identifies:
    - Consistent themes (across multiple sources)
    - Emerging themes (new/growing)
    - Declining themes (fading)
    - Contested themes (different framing)
    - Unique themes (specific to one source)
    """
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    def __init__(self, bedrock_runtime):
        """
        Initialize the pattern detector.
        
        Args:
            bedrock_runtime: Boto3 Bedrock runtime client
        """
        self.bedrock = bedrock_runtime
    
    def detect_patterns(
        self,
        documents: List[Dict],
        collections: List[Dict],
        evaluation_questions: List[str] = None,
        context: str = ""
    ) -> Generator[Dict, None, Dict]:
        """
        Detect patterns across documents.
        
        Args:
            documents: List of document dicts with collection_id
            collections: List of collection metadata
            evaluation_questions: Optional list of EQs to map patterns to
            context: Analysis context
        
        Yields:
            Progress events
        
        Returns:
            Dict with patterns, themes, language_changes
        """
        yield {"type": "start", "message": "Analyzing patterns and themes..."}
        
        # Group documents by collection
        grouped = self._group_documents(documents, collections)
        
        yield {
            "type": "grouped",
            "groups": list(grouped.keys()),
            "message": f"Grouped documents into {len(grouped)} collections"
        }
        
        # Extract themes per group
        group_themes = {}
        for group_name, group_docs in grouped.items():
            yield {
                "type": "analyzing_group",
                "group": group_name,
                "doc_count": len(group_docs)
            }
            
            themes = self._extract_themes(group_docs, context)
            group_themes[group_name] = themes
            
            yield {
                "type": "themes_extracted",
                "group": group_name,
                "theme_count": len(themes)
            }
        
        yield {
            "type": "detecting_patterns",
            "message": "Detecting cross-group patterns..."
        }
        
        # Detect cross-group patterns
        raw_patterns = self._detect_cross_group_patterns(group_themes, context)
        
        yield {
            "type": "detecting_language",
            "message": "Analyzing language evolution..."
        }
        
        # Detect language evolution
        language_changes = self._detect_language_evolution(documents, context)
        
        # Build Pattern objects
        patterns = []
        for rp in raw_patterns:
            pattern_type_str = rp.get('type', 'consistent').lower()
            pattern_type_map = {
                'consistent': PatternType.CONSISTENT,
                'emerging': PatternType.EMERGING,
                'declining': PatternType.DECLINING,
                'contested': PatternType.CONTESTED,
                'unique': PatternType.UNIQUE
            }
            
            pattern = Pattern(
                pattern_id=generate_pattern_id(),
                name=rp.get('name', ''),
                description=rp.get('description', ''),
                pattern_type=pattern_type_map.get(pattern_type_str, PatternType.CONSISTENT),
                groups=rp.get('groups', []),
                occurrences=rp.get('evidence', []),
                significance=rp.get('significance', ''),
                eq_relevance=[]
            )
            patterns.append(pattern)
        
        # Map to evaluation questions if provided
        if evaluation_questions:
            yield {
                "type": "mapping_eq",
                "message": "Mapping patterns to evaluation questions..."
            }
            eq_mapping = self._map_to_evaluation_questions(patterns, evaluation_questions)
            for pattern in patterns:
                pattern.eq_relevance = eq_mapping.get(pattern.pattern_id, [])
        
        yield {
            "type": "complete",
            "patterns": [p.to_dict() for p in patterns],
            "theme_evolution": group_themes,
            "language_changes": language_changes,
            "pattern_count": len(patterns)
        }
        
        return {
            'patterns': patterns,
            'theme_evolution': group_themes,
            'language_changes': language_changes
        }
    
    def _group_documents(
        self, 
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
    
    def _extract_themes(self, documents: List[Dict], context: str) -> List[Dict]:
        """Extract themes from a group of documents."""
        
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
- example_quotes: 2-3 brief representative quotes from the documents

Return a JSON array of themes (max 10 most important themes).
Focus on substantive policy themes, not procedural topics.
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 3000, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            return self._parse_json_response(text)
            
        except Exception as e:
            print(f"Error extracting themes: {e}")
            return []
    
    def _detect_cross_group_patterns(
        self, 
        group_themes: Dict[str, List[Dict]],
        context: str
    ) -> List[Dict]:
        """Detect patterns that span multiple groups."""
        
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
- id: Pattern ID (e.g., "P1", "P2")
- type: consistent/emerging/declining/contested/unique
- name: Pattern name (clear, descriptive)
- description: What the pattern shows (2-3 sentences)
- groups: Which groups it appears in
- significance: Why this matters for the analysis
- evidence: Supporting observations (list of specific examples)

Return a JSON array of patterns (max 15 most significant patterns).
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 3000, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            return self._parse_json_response(text)
            
        except Exception as e:
            print(f"Error detecting cross-group patterns: {e}")
            return []
    
    def _detect_language_evolution(
        self, 
        documents: List[Dict],
        context: str
    ) -> List[Dict]:
        """Detect language and framing changes across documents."""
        
        if len(documents) < 2:
            return []
        
        # Sample documents for comparison
        sample_docs = documents[:8]
        
        doc_excerpts = []
        for doc in sample_docs:
            excerpt = {
                'filename': doc.get('filename', ''),
                'collection': doc.get('collection_id', ''),
                'text': doc.get('text', '')[:3000]
            }
            doc_excerpts.append(excerpt)
        
        prompt = f"""Analyze language and framing evolution across these documents.

{f"CONTEXT: {context}" if context else ""}

DOCUMENTS:
{json.dumps(doc_excerpts, indent=2, default=str)}

Identify:
1. TERMINOLOGY CHANGES - Key terms that appear differently across documents
2. FRAMING SHIFTS - Changes in how issues are presented or positioned
3. TONE CHANGES - Shifts in urgency, formality, or sentiment
4. NEW CONCEPTS - Concepts that emerge in some documents but not others
5. LANGUAGE PATTERNS - Consistent phrases or formulations

For each change, provide:
- type: terminology/framing/tone/concept/pattern
- name: Brief name for the change
- description: What changed and how
- examples: Specific examples from documents
- documents: Which documents show this

Return a JSON array of language changes (max 10).
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 2500, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            return self._parse_json_response(text)
            
        except Exception as e:
            print(f"Error detecting language evolution: {e}")
            return []
    
    def _map_to_evaluation_questions(
        self, 
        patterns: List[Pattern],
        evaluation_questions: List[str]
    ) -> Dict[str, List[str]]:
        """Map patterns to evaluation questions."""
        
        if not patterns or not evaluation_questions:
            return {}
        
        pattern_summaries = [
            {
                'id': p.pattern_id,
                'name': p.name,
                'description': p.description,
                'type': p.pattern_type.value
            }
            for p in patterns
        ]
        
        prompt = f"""Map these patterns to the evaluation questions they help answer.

PATTERNS:
{json.dumps(pattern_summaries, indent=2)}

EVALUATION QUESTIONS:
{json.dumps(list(enumerate(evaluation_questions, 1)), indent=2)}

For each pattern, identify which evaluation questions (by number) it is relevant to.
A pattern is relevant if it provides evidence, insights, or context for answering the question.

Return a JSON object mapping pattern IDs to lists of relevant EQ numbers:
{{"pattern_id_1": [1, 3], "pattern_id_2": [2], ...}}

Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 1000, "temperature": 0}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            
            # Parse JSON
            if "```" in text:
                text = text.split("```")[1].split("```")[0]
                if text.startswith("json"):
                    text = text[4:]
            
            mapping = json.loads(text.strip())
            
            # Convert EQ numbers to strings like "EQ1", "EQ2"
            result = {}
            for pattern_id, eq_nums in mapping.items():
                result[pattern_id] = [f"EQ{n}" for n in eq_nums if isinstance(n, int)]
            
            return result
            
        except Exception as e:
            print(f"Error mapping patterns to EQs: {e}")
            return {}
    
    def _parse_json_response(self, text: str) -> List[Dict]:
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


def run_pattern_detection(
    bedrock_runtime,
    documents: List[Dict],
    collections: List[Dict],
    evaluation_questions: List[str] = None,
    context: str = ""
) -> Generator[Dict, None, Dict]:
    """
    Convenience function to run pattern detection.
    
    Args:
        bedrock_runtime: Boto3 Bedrock runtime client
        documents: List of document dicts
        collections: Collection metadata
        evaluation_questions: Optional EQs
        context: Analysis context
    
    Yields:
        Progress events
    
    Returns:
        Dict with patterns, themes, language_changes
    """
    detector = PatternDetector(bedrock_runtime)
    return detector.detect_patterns(
        documents=documents,
        collections=collections,
        evaluation_questions=evaluation_questions,
        context=context
    )

