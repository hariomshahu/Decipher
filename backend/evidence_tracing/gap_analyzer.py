"""
Gap Analyzer
Identifies gaps in evidence, coverage, and perspectives based on evaluation questions.

Features:
- Coverage gap detection (narratives not appearing where expected)
- Evidence gap identification
- Actor representation gaps
- Topic/perspective gaps
- Recommendations generation
"""

import json
from typing import List, Dict, Generator, Optional

from .models import (
    Gap, GapType, Narrative, NarrativeTrace, Pattern,
    generate_gap_id
)


class GapAnalyzer:
    """
    Analyze gaps relative to evaluation questions and expected coverage.
    
    Gap types:
    - Coverage: Narratives not appearing in expected places
    - Evidence: Missing data or support for claims
    - Actor: Important actors not represented
    - Perspective: Missing viewpoints
    - Data: Missing quantitative information
    """
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    def __init__(self, bedrock_runtime):
        """
        Initialize the gap analyzer.
        
        Args:
            bedrock_runtime: Boto3 Bedrock runtime client
        """
        self.bedrock = bedrock_runtime
    
    def analyze_gaps(
        self,
        documents: List[Dict],
        narratives: List[Narrative],
        traces: List[NarrativeTrace],
        patterns: List[Pattern],
        evaluation_questions: List[str],
        collections: List[Dict],
        context: str = ""
    ) -> Generator[Dict, None, Dict]:
        """
        Identify gaps in evidence and coverage.
        
        Args:
            documents: All project documents
            narratives: Extracted narratives
            traces: Narrative traces
            patterns: Detected patterns
            evaluation_questions: List of EQs to analyze against
            collections: Collection metadata
            context: Analysis context
        
        Yields:
            Progress events
        
        Returns:
            Dict with gaps, recommendations, summary
        """
        yield {"type": "start", "message": "Analyzing gaps in evidence and coverage..."}
        
        all_gaps = []
        
        # Analyze narrative coverage gaps
        yield {"type": "analyzing", "phase": "coverage_gaps"}
        coverage_gaps = self._analyze_coverage_gaps(narratives, traces, collections)
        all_gaps.extend(coverage_gaps)
        
        yield {
            "type": "phase_complete",
            "phase": "coverage_gaps",
            "count": len(coverage_gaps)
        }
        
        # Analyze gaps per evaluation question
        for i, eq in enumerate(evaluation_questions):
            yield {
                "type": "analyzing",
                "phase": "eq_analysis",
                "eq_number": i + 1,
                "eq": eq[:100]
            }
            
            eq_gaps = self._analyze_eq_gaps(
                eq=eq,
                eq_number=i + 1,
                documents=documents,
                narratives=narratives,
                patterns=patterns,
                context=context
            )
            all_gaps.extend(eq_gaps)
        
        yield {
            "type": "phase_complete",
            "phase": "eq_analysis",
            "count": len([g for g in all_gaps if g.eq_reference])
        }
        
        # Identify actor representation gaps
        yield {"type": "analyzing", "phase": "actor_gaps"}
        actor_gaps = self._identify_actor_gaps(documents, narratives, context)
        all_gaps.extend(actor_gaps)
        
        yield {
            "type": "phase_complete",
            "phase": "actor_gaps",
            "count": len(actor_gaps)
        }
        
        # Generate recommendations
        yield {"type": "generating", "phase": "recommendations"}
        recommendations = self._generate_recommendations(all_gaps, evaluation_questions)
        
        # Create summary
        summary = self._summarize_gaps(all_gaps)
        
        yield {
            "type": "complete",
            "gaps": [g.to_dict() for g in all_gaps],
            "recommendations": recommendations,
            "summary": summary,
            "gap_count": len(all_gaps)
        }
        
        return {
            'gaps': all_gaps,
            'recommendations': recommendations,
            'summary': summary
        }
    
    def _analyze_coverage_gaps(
        self,
        narratives: List[Narrative],
        traces: List[NarrativeTrace],
        collections: List[Dict]
    ) -> List[Gap]:
        """Analyze where narratives are NOT appearing."""
        
        gaps = []
        
        # Get target collection IDs
        target_collections = [
            c for c in collections 
            if c.get('collection_type') != 'source'
        ]
        
        if not target_collections:
            return gaps
        
        for narrative in narratives:
            # Find which collections this narrative appears in
            narrative_traces = [
                t for t in traces if t.narrative_id == narrative.narrative_id
            ]
            traced_collections = set(t.collection_id for t in narrative_traces)
            
            # Find collections where it doesn't appear
            missing_collections = []
            for col in target_collections:
                if col.get('collection_id') not in traced_collections:
                    missing_collections.append(col.get('name', col.get('collection_id')))
            
            # If narrative is missing from more than half of collections, flag it
            if len(missing_collections) > len(target_collections) / 2:
                gap = Gap(
                    gap_id=generate_gap_id(),
                    gap_type=GapType.COVERAGE,
                    description=f"Narrative '{narrative.text[:80]}...' not found in: {', '.join(missing_collections)}",
                    importance='important' if len(missing_collections) > len(target_collections) * 0.7 else 'nice_to_have',
                    potential_sources=missing_collections,
                    eq_reference='',
                    recommendations=[
                        f"Search for related content in {missing_collections[0]} using alternative keywords",
                        "Consider if this narrative is specific to certain forums/contexts"
                    ]
                )
                gaps.append(gap)
        
        return gaps
    
    def _analyze_eq_gaps(
        self,
        eq: str,
        eq_number: int,
        documents: List[Dict],
        narratives: List[Narrative],
        patterns: List[Pattern],
        context: str
    ) -> List[Gap]:
        """
        Analyze gaps relative to a specific evaluation question.
        
        GROUNDED APPROACH: Only report gaps we can prove exist by:
        1. First analyzing what the EQ asks about
        2. Searching existing evidence for each aspect
        3. Only flagging as gap if evidence is truly absent
        """
        
        # Step 1: Break down the EQ into searchable aspects
        eq_aspects = self._extract_eq_aspects(eq)
        
        # Prepare summary of available evidence
        narrative_texts = [n.text for n in narratives]
        doc_names = [d.get('filename', '') for d in documents[:20]]
        
        # Step 2: For each aspect, search existing evidence
        gaps = []
        search_terms_used = []
        
        for aspect in eq_aspects:
            # Search narratives for this aspect
            matching_narratives = self._search_narratives_for_aspect(aspect, narratives)
            search_terms_used.append(aspect)
            
            # If no evidence found, it's a verified gap
            if not matching_narratives:
                # Confirm with LLM that this is truly missing
                is_real_gap, description = self._verify_gap_with_llm(
                    aspect=aspect,
                    eq=eq,
                    eq_number=eq_number,
                    narrative_texts=narrative_texts[:20],
                    context=context
                )
                
                if is_real_gap:
                    gap = Gap(
                        gap_id=generate_gap_id(),
                        gap_type=GapType.EVIDENCE,
                        description=description or f"No evidence found for: {aspect}",
                        importance='important',
                        potential_sources=[],
                        eq_reference=f"EQ{eq_number}",
                        recommendations=[f"Search for documents specifically addressing: {aspect}"],
                        verified=True,
                        search_conducted=True,
                        documents_searched=len(documents),
                        search_terms_used=[aspect],
                        confidence_score=0.8,
                        evidence_found=[]
                    )
                    gaps.append(gap)
            else:
                # Partial evidence found - check if it's sufficient
                if len(matching_narratives) < 2:
                    gap = Gap(
                        gap_id=generate_gap_id(),
                        gap_type=GapType.EVIDENCE,
                        description=f"Limited evidence for: {aspect} (only {len(matching_narratives)} reference found)",
                        importance='nice_to_have',
                        potential_sources=[],
                        eq_reference=f"EQ{eq_number}",
                        recommendations=[f"Consider additional sources for: {aspect}"],
                        verified=True,
                        search_conducted=True,
                        documents_searched=len(documents),
                        search_terms_used=[aspect],
                        confidence_score=0.5,
                        evidence_found=[n.text[:100] for n in matching_narratives]
                    )
                    gaps.append(gap)
        
        return gaps[:5]  # Limit to 5 gaps per EQ
    
    def _extract_eq_aspects(self, eq: str) -> List[str]:
        """Extract key aspects/topics that the EQ asks about."""
        prompt = f"""Extract the key aspects/topics that this evaluation question is asking about.

EVALUATION QUESTION:
{eq}

Return a JSON array of 3-5 specific aspects that would need evidence to answer this question.
Each aspect should be a specific, searchable topic (not a full sentence).

Example: ["cost effectiveness data", "implementation timeline", "stakeholder perspectives"]

Return ONLY valid JSON array, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 500, "temperature": 0.1}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            aspects = self._parse_json_response(text)
            
            if isinstance(aspects, list):
                return [str(a) for a in aspects[:5]]
            return [eq[:100]]  # Fallback: use EQ itself as search term
            
        except Exception as e:
            print(f"Error extracting EQ aspects: {e}")
            return [eq[:100]]
    
    def _search_narratives_for_aspect(
        self,
        aspect: str,
        narratives: List[Narrative]
    ) -> List[Narrative]:
        """Search narratives for content related to an aspect."""
        aspect_lower = aspect.lower()
        aspect_words = set(aspect_lower.split())
        
        # Remove common words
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
            
            # Check for keyword matches
            text_words = set(text_lower.split())
            overlap = len(aspect_keywords & text_words)
            
            # Check if aspect is in themes
            theme_match = any(aspect_lower in t or t in aspect_lower for t in themes_lower)
            
            # Check for phrase match
            phrase_match = aspect_lower in text_lower
            
            if phrase_match or theme_match or overlap >= 2:
                matching.append(narrative)
        
        return matching
    
    def _verify_gap_with_llm(
        self,
        aspect: str,
        eq: str,
        eq_number: int,
        narrative_texts: List[str],
        context: str
    ) -> tuple:
        """
        Use LLM to verify that a gap is real by reviewing available evidence.
        Returns (is_real_gap: bool, description: str)
        """
        prompt = f"""I searched for evidence about "{aspect}" to help answer this evaluation question:

EQ{eq_number}: {eq}

Here is ALL the evidence I found:
{json.dumps(narrative_texts, indent=2)}

TASK: Is there REALLY no evidence about "{aspect}" in the narratives above?

Be STRICT - only confirm a gap if the evidence truly doesn't address this aspect.
If there's partial or indirect evidence, it's NOT a gap.

Return JSON:
{{
  "is_gap": true/false,
  "description": "If gap, specific description of what's missing. If not gap, explain what evidence was found."
}}

Return ONLY valid JSON, no markdown."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 500, "temperature": 0.0}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            
            # Parse JSON
            if "```json" in text:
                text = text.split("```json")[1].split("```")[0]
            elif "```" in text:
                text = text.split("```")[1].split("```")[0]
            
            result = json.loads(text.strip())
            return result.get('is_gap', False), result.get('description', '')
            
        except Exception as e:
            print(f"Error verifying gap: {e}")
            return False, ""  # Default to not reporting gap if verification fails
    
    def _identify_actor_gaps(
        self,
        documents: List[Dict],
        narratives: List[Narrative],
        context: str
    ) -> List[Gap]:
        """Identify important actors that may be underrepresented."""
        
        # Collect all mentioned actors
        all_actors = set()
        for narrative in narratives:
            all_actors.update(narrative.actors)
        
        doc_names = [d.get('filename', '') for d in documents[:15]]
        
        prompt = f"""Identify important actors who may be underrepresented in this analysis.

{f"CONTEXT: {context}" if context else ""}

DOCUMENTS ANALYZED: {', '.join(doc_names)}

ACTORS CURRENTLY IDENTIFIED: {', '.join(list(all_actors)[:30])}

TASK: Identify important actors, organizations, or stakeholder groups that are:
1. Likely relevant to this topic but not well-represented
2. Expected to have influence but not appearing in findings
3. Important for a complete analysis but potentially missing

For each actor gap, provide:
- type: "actor"
- description: Who is missing and why they matter
- importance: critical/important/nice_to_have
- potential_sources: Types of documents that might include their perspective

Return a JSON array of actor gaps (max 5).
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 1500, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            raw_gaps = self._parse_json_response(text)
            
            gaps = []
            for rg in raw_gaps:
                gap = Gap(
                    gap_id=generate_gap_id(),
                    gap_type=GapType.ACTOR,
                    description=rg.get('description', ''),
                    importance=rg.get('importance', 'important'),
                    potential_sources=rg.get('potential_sources', []),
                    eq_reference='',
                    recommendations=[]
                )
                gaps.append(gap)
            
            return gaps
            
        except Exception as e:
            print(f"Error identifying actor gaps: {e}")
            return []
    
    def _generate_recommendations(
        self,
        gaps: List[Gap],
        evaluation_questions: List[str]
    ) -> List[Dict]:
        """Generate actionable recommendations based on gaps."""
        
        if not gaps:
            return []
        
        gap_summaries = [
            {
                'type': g.gap_type.value,
                'description': g.description[:150],
                'importance': g.importance,
                'eq': g.eq_reference
            }
            for g in gaps[:15]
        ]
        
        prompt = f"""Generate actionable recommendations to address these gaps.

GAPS IDENTIFIED:
{json.dumps(gap_summaries, indent=2)}

EVALUATION QUESTIONS:
{json.dumps(list(enumerate(evaluation_questions, 1)), indent=2)}

Generate 5-8 prioritized recommendations that would:
1. Address the most critical gaps
2. Improve the overall analysis
3. Be actionable and specific

For each recommendation:
- priority: high/medium/low
- title: Brief title (5-10 words)
- description: What to do and why (2-3 sentences)
- addresses_gaps: Which gap types this addresses
- effort: low/medium/high (estimated effort to implement)

Return a JSON array of recommendations sorted by priority.
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 2000, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            return self._parse_json_response(text)
            
        except Exception as e:
            print(f"Error generating recommendations: {e}")
            return []
    
    def _summarize_gaps(self, gaps: List[Gap]) -> Dict:
        """Create a summary of all gaps."""
        
        summary = {
            'total_gaps': len(gaps),
            'by_type': {},
            'by_importance': {},
            'by_eq': {},
            'critical_gaps': []
        }
        
        for gap in gaps:
            # Count by type
            gap_type = gap.gap_type.value
            summary['by_type'][gap_type] = summary['by_type'].get(gap_type, 0) + 1
            
            # Count by importance
            importance = gap.importance
            summary['by_importance'][importance] = summary['by_importance'].get(importance, 0) + 1
            
            # Count by EQ
            if gap.eq_reference:
                summary['by_eq'][gap.eq_reference] = summary['by_eq'].get(gap.eq_reference, 0) + 1
            
            # Track critical gaps
            if gap.importance == 'critical':
                summary['critical_gaps'].append({
                    'type': gap_type,
                    'description': gap.description[:100],
                    'eq': gap.eq_reference
                })
        
        return summary
    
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


def run_gap_analysis(
    bedrock_runtime,
    documents: List[Dict],
    narratives: List[Narrative],
    traces: List[NarrativeTrace],
    patterns: List[Pattern],
    evaluation_questions: List[str],
    collections: List[Dict],
    context: str = ""
) -> Generator[Dict, None, Dict]:
    """
    Convenience function to run gap analysis.
    
    Args:
        bedrock_runtime: Boto3 Bedrock runtime client
        documents: All project documents
        narratives: Extracted narratives
        traces: Narrative traces
        patterns: Detected patterns
        evaluation_questions: List of EQs
        collections: Collection metadata
        context: Analysis context
    
    Yields:
        Progress events
    
    Returns:
        Dict with gaps, recommendations, summary
    """
    analyzer = GapAnalyzer(bedrock_runtime)
    return analyzer.analyze_gaps(
        documents=documents,
        narratives=narratives,
        traces=traces,
        patterns=patterns,
        evaluation_questions=evaluation_questions,
        collections=collections,
        context=context
    )

