"""
Comparison Generator
Generates comparison tables and summaries for multilateral fora analysis.

Features:
- Fora comparison matrices
- Policy position comparisons
- Actor stance comparisons
- Summary generation
"""

import json
from typing import List, Dict, Generator, Optional
from datetime import datetime

from .models import (
    Narrative, NarrativeTrace, Actor, Pattern, DocumentCollection
)


class ComparisonGenerator:
    """
    Generate comparison tables and summaries for landscape analysis.
    
    Creates:
    - Multilateral fora comparison tables
    - Actor position comparisons
    - Theme coverage matrices
    - Summary documents
    """
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    def __init__(self, bedrock_runtime):
        """
        Initialize the comparison generator.
        
        Args:
            bedrock_runtime: Boto3 Bedrock runtime client
        """
        self.bedrock = bedrock_runtime
    
    def generate_fora_comparison(
        self,
        collections: List[Dict],
        documents: List[Dict],
        narratives: List[Narrative],
        traces: List[NarrativeTrace],
        patterns: List[Pattern],
        themes: List[str] = None,
        context: str = ""
    ) -> Generator[Dict, None, Dict]:
        """
        Generate a comparison table across multilateral fora.
        
        Args:
            collections: List of collection metadata (fora)
            documents: All documents
            narratives: Extracted narratives
            traces: Narrative traces
            patterns: Detected patterns
            themes: Optional list of themes to compare on
            context: Analysis context
        
        Yields:
            Progress events
        
        Returns:
            Dict with comparison_table, summary, highlights
        """
        yield {"type": "start", "message": "Generating multilateral fora comparison..."}
        
        # Filter to fora collections only
        fora_collections = [
            c for c in collections 
            if c.get('collection_type') in ['fora', 'FORA']
        ]
        
        if not fora_collections:
            # If no explicit fora, use all non-source collections
            fora_collections = [
                c for c in collections
                if c.get('collection_type') != 'source'
            ]
        
        if len(fora_collections) < 2:
            yield {
                "type": "warning",
                "message": "Need at least 2 fora/collections for comparison"
            }
            return {"comparison_table": [], "summary": "", "highlights": []}
        
        yield {
            "type": "analyzing",
            "message": f"Comparing {len(fora_collections)} fora..."
        }
        
        # Build comparison data per forum
        fora_data = {}
        for col in fora_collections:
            col_id = col.get('collection_id', '')
            col_name = col.get('name', col_id)
            
            # Get documents in this collection
            col_docs = [d for d in documents if d.get('collection_id') == col_id]
            
            # Get traces in this collection
            col_traces = [t for t in traces if t.collection_id == col_id]
            
            # Get patterns mentioning this collection
            col_patterns = [p for p in patterns if col_name in p.groups or col_id in p.groups]
            
            fora_data[col_name] = {
                'collection_id': col_id,
                'document_count': len(col_docs),
                'narrative_coverage': len(set(t.narrative_id for t in col_traces)),
                'total_traces': len(col_traces),
                'patterns': [p.name for p in col_patterns],
                'documents': [d.get('filename', '') for d in col_docs]
            }
        
        yield {
            "type": "building_comparison",
            "message": "Building comparison matrix..."
        }
        
        # Generate comparison table using LLM
        comparison_table = self._generate_comparison_table(
            fora_data=fora_data,
            narratives=narratives,
            traces=traces,
            themes=themes,
            context=context
        )
        
        yield {
            "type": "generating_summary",
            "message": "Generating comparison summary..."
        }
        
        # Generate summary
        summary = self._generate_comparison_summary(
            fora_data=fora_data,
            comparison_table=comparison_table,
            context=context
        )
        
        # Extract highlights
        highlights = self._extract_highlights(comparison_table)
        
        yield {
            "type": "complete",
            "comparison_table": comparison_table,
            "summary": summary,
            "highlights": highlights,
            "fora_compared": list(fora_data.keys())
        }
        
        return {
            'comparison_table': comparison_table,
            'summary': summary,
            'highlights': highlights,
            'fora_data': fora_data
        }
    
    def generate_actor_comparison(
        self,
        actors: List[Actor],
        documents: List[Dict],
        context: str = ""
    ) -> Generator[Dict, None, Dict]:
        """
        Generate a comparison of actor positions and stances.
        
        Args:
            actors: List of Actor objects
            documents: All documents
            context: Analysis context
        
        Yields:
            Progress events
        
        Returns:
            Dict with actor_comparison, summary
        """
        yield {"type": "start", "message": "Generating actor comparison..."}
        
        if len(actors) < 2:
            yield {"type": "warning", "message": "Need at least 2 actors for comparison"}
            return {"actor_comparison": [], "summary": ""}
        
        # Take top actors by mentions
        top_actors = sorted(actors, key=lambda a: a.mentions, reverse=True)[:15]
        
        yield {
            "type": "analyzing",
            "message": f"Comparing {len(top_actors)} key actors..."
        }
        
        # Build actor profiles
        actor_profiles = []
        for actor in top_actors:
            profile = {
                'name': actor.name,
                'type': actor.actor_type,
                'roles': actor.roles[:5],
                'positions': actor.positions[:5],
                'mentions': actor.mentions,
                'relationships': [
                    {
                        'target': r.target_actor,
                        'type': r.relationship_type
                    }
                    for r in actor.relationships[:5]
                ]
            }
            actor_profiles.append(profile)
        
        # Generate comparison
        comparison = self._generate_actor_table(actor_profiles, context)
        
        # Generate summary
        summary = self._generate_actor_summary(actor_profiles, context)
        
        yield {
            "type": "complete",
            "actor_comparison": comparison,
            "summary": summary,
            "actors_compared": len(top_actors)
        }
        
        return {
            'actor_comparison': comparison,
            'summary': summary
        }
    
    def _generate_comparison_table(
        self,
        fora_data: Dict,
        narratives: List[Narrative],
        traces: List[NarrativeTrace],
        themes: List[str],
        context: str
    ) -> List[Dict]:
        """Generate the main comparison table."""
        
        # Determine comparison dimensions
        if themes:
            dimensions = themes
        else:
            # Extract common themes from narratives
            all_themes = []
            for n in narratives:
                all_themes.extend(n.themes)
            # Get most common themes
            theme_counts = {}
            for t in all_themes:
                theme_counts[t] = theme_counts.get(t, 0) + 1
            dimensions = sorted(theme_counts.keys(), key=lambda x: -theme_counts[x])[:8]
        
        fora_names = list(fora_data.keys())
        
        prompt = f"""Create a comparison table for these multilateral fora across key dimensions.

{f"CONTEXT: {context}" if context else ""}

FORA TO COMPARE: {', '.join(fora_names)}

FORA DATA:
{json.dumps(fora_data, indent=2, default=str)}

COMPARISON DIMENSIONS (themes/topics): {', '.join(dimensions) if dimensions else 'Identify key themes to compare'}

NARRATIVES SUMMARY:
{json.dumps([{'text': n.text[:100], 'themes': n.themes} for n in narratives[:10]], indent=2)}

Create a comparison table with:
1. Rows = comparison dimensions/themes
2. Columns = each forum
3. Cells = how each forum addresses that theme (brief: 1-2 sentences)

For each row, provide:
- dimension: The theme/topic being compared
- comparisons: Object with forum name as key, description as value
- consensus: Do fora agree or disagree on this?
- notes: Any important observations

Return a JSON array of row objects.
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
            print(f"Error generating comparison table: {e}")
            return []
    
    def _generate_comparison_summary(
        self,
        fora_data: Dict,
        comparison_table: List[Dict],
        context: str
    ) -> str:
        """Generate a narrative summary of the comparison."""
        
        prompt = f"""Write a concise summary of this multilateral fora comparison.

{f"CONTEXT: {context}" if context else ""}

FORA DATA:
{json.dumps(fora_data, indent=2, default=str)}

COMPARISON TABLE:
{json.dumps(comparison_table, indent=2, default=str)}

Write a 3-4 paragraph summary that:
1. Highlights key similarities across fora
2. Notes significant differences or divergences
3. Identifies any consensus areas
4. Points out unique contributions from specific fora

Write in professional, analytical prose. Be specific with examples.
Return ONLY the summary text, no JSON formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 1500, "temperature": 0.3}
            )
            
            return response['output']['message']['content'][0]['text'].strip()
            
        except Exception as e:
            print(f"Error generating comparison summary: {e}")
            return ""
    
    def _generate_actor_table(
        self,
        actor_profiles: List[Dict],
        context: str
    ) -> List[Dict]:
        """Generate actor comparison table."""
        
        prompt = f"""Create a comparison table for these key actors.

{f"CONTEXT: {context}" if context else ""}

ACTOR PROFILES:
{json.dumps(actor_profiles, indent=2, default=str)}

Create a comparison showing:
1. Actor name and type
2. Primary roles
3. Key positions/stances
4. Key relationships
5. Influence level (based on mentions and relationships)

For each actor, provide:
- name: Actor name
- type: Actor type
- primary_role: Main role in this context
- key_position: Most notable position or stance
- influence: high/medium/low
- key_relationships: List of important relationships

Return a JSON array of actor comparison objects.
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
            print(f"Error generating actor table: {e}")
            return []
    
    def _generate_actor_summary(
        self,
        actor_profiles: List[Dict],
        context: str
    ) -> str:
        """Generate actor comparison summary."""
        
        prompt = f"""Write a brief summary of these key actors and their positions.

{f"CONTEXT: {context}" if context else ""}

ACTORS:
{json.dumps(actor_profiles, indent=2, default=str)}

Write 2-3 paragraphs summarizing:
1. The key actor landscape
2. Notable alliances or oppositions
3. Power dynamics and influence patterns

Be specific about actor names and relationships.
Return ONLY the summary text."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 1000, "temperature": 0.3}
            )
            
            return response['output']['message']['content'][0]['text'].strip()
            
        except Exception as e:
            print(f"Error generating actor summary: {e}")
            return ""
    
    def _extract_highlights(self, comparison_table: List[Dict]) -> List[Dict]:
        """Extract key highlights from comparison table."""
        
        highlights = []
        
        for row in comparison_table:
            # Check for consensus
            if row.get('consensus') == 'agree':
                highlights.append({
                    'type': 'consensus',
                    'dimension': row.get('dimension', ''),
                    'description': f"Agreement found on: {row.get('dimension', '')}"
                })
            elif row.get('consensus') == 'disagree':
                highlights.append({
                    'type': 'divergence',
                    'dimension': row.get('dimension', ''),
                    'description': f"Divergence on: {row.get('dimension', '')}"
                })
            
            # Check notes for important observations
            notes = row.get('notes', '')
            if notes and len(notes) > 20:
                highlights.append({
                    'type': 'observation',
                    'dimension': row.get('dimension', ''),
                    'description': notes[:200]
                })
        
        return highlights[:10]  # Limit to top 10 highlights
    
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


def run_fora_comparison(
    bedrock_runtime,
    collections: List[Dict],
    documents: List[Dict],
    narratives: List[Narrative],
    traces: List[NarrativeTrace],
    patterns: List[Pattern],
    context: str = ""
) -> Generator[Dict, None, Dict]:
    """
    Convenience function to run fora comparison.
    """
    generator = ComparisonGenerator(bedrock_runtime)
    return generator.generate_fora_comparison(
        collections=collections,
        documents=documents,
        narratives=narratives,
        traces=traces,
        patterns=patterns,
        context=context
    )

