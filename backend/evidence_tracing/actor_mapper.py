"""
Actor Mapper
Extracts and links actors, organizations, and entities across documents.
Creates a relationship network for visualization.

Features:
- Named entity extraction
- Relationship detection
- Network graph building
- Actor consolidation across documents
"""

import json
import re
from typing import List, Dict, Generator, Optional
from collections import defaultdict

from .models import (
    Actor, ActorRelationship, generate_actor_id
)
from .citation_verifier import entity_resolver


class ActorMapper:
    """
    Map actors and their relationships across documents.
    
    Extracts:
    - Organizations
    - Government bodies
    - International organizations
    - NGOs
    - Key individuals
    - Coalitions and alliances
    """
    
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    
    ENTITY_TYPES = [
        'organization',
        'government_body', 
        'international_org',
        'ngo',
        'private_sector',
        'individual',
        'coalition',
        'research_institution'
    ]
    
    RELATIONSHIP_TYPES = [
        'partners_with',
        'funds',
        'opposes',
        'regulates',
        'member_of',
        'leads',
        'supports',
        'advises',
        'collaborates_with',
        'competes_with'
    ]
    
    def __init__(self, bedrock_runtime):
        """
        Initialize the actor mapper.
        
        Args:
            bedrock_runtime: Boto3 Bedrock runtime client
        """
        self.bedrock = bedrock_runtime
    
    def extract_actors(
        self,
        documents: List[Dict],
        context: str = ""
    ) -> Generator[Dict, None, Dict]:
        """
        Extract all actors from documents with relationships using multi-pass validation.
        
        Uses a 3-pass approach:
        1. Initial extraction - get candidate entities from each document
        2. LLM validation - validate each candidate is a real, specific organization
        3. Consolidation - merge validated entities and extract relationships
        
        Args:
            documents: List of document dicts with 'doc_id', 'filename', 'text'
            context: Additional context about the analysis
        
        Yields:
            Progress events
        
        Returns:
            Dict with 'actors', 'relationships', 'network'
        """
        yield {"type": "start", "message": "Starting multi-pass actor extraction..."}
        
        # ==========================================
        # PASS 1: Extract candidate entities
        # ==========================================
        yield {"type": "phase", "phase": 1, "message": "Phase 1: Extracting candidate entities..."}
        
        all_candidates = []
        
        for i, doc in enumerate(documents):
            yield {
                "type": "processing",
                "phase": 1,
                "document": doc.get('filename', ''),
                "current": i + 1,
                "total": len(documents)
            }
            
            # Extract entities from this document
            entities = self._extract_entities(doc, context)
            
            # Add document reference to each entity
            for entity in entities:
                entity['source_doc_id'] = doc.get('doc_id', '')
                entity['source_filename'] = doc.get('filename', '')
            
            all_candidates.extend(entities)
            
            yield {
                "type": "entities_found",
                "document": doc.get('filename', ''),
                "count": len(entities)
            }
        
        yield {
            "type": "phase_complete",
            "phase": 1,
            "message": f"Found {len(all_candidates)} candidate entities"
        }
        
        # ==========================================
        # PASS 2: Validate entities with LLM
        # ==========================================
        yield {"type": "phase", "phase": 2, "message": "Phase 2: Validating entities..."}
        
        # Batch validate candidates
        validated_entities = self._validate_entities_batch(all_candidates)
        
        yield {
            "type": "phase_complete",
            "phase": 2,
            "message": f"Validated {len(validated_entities)} real organizations"
        }
        
        # ==========================================
        # PASS 3: Consolidate and build actor network
        # ==========================================
        yield {"type": "phase", "phase": 3, "message": "Phase 3: Consolidating actors..."}
        
        all_actors = {}
        all_relationships = []
        
        for entity in validated_entities:
            entity_name = entity.get('name', '')
            # Skip invalid/generic actors (belt and suspenders check)
            if not self._is_valid_actor(entity_name):
                continue
                
            actor_id = self._normalize_name(entity_name)
            if not actor_id:
                continue
            
            # Ensure roles and positions are lists
            entity_roles = entity.get('roles', [])
            if isinstance(entity_roles, str):
                entity_roles = [entity_roles] if entity_roles else []
            entity_positions = entity.get('positions', [])
            if isinstance(entity_positions, str):
                entity_positions = [entity_positions] if entity_positions else []
            entity_aliases = entity.get('aliases', [])
            if isinstance(entity_aliases, str):
                entity_aliases = [entity_aliases] if entity_aliases else []
            
            if actor_id in all_actors:
                # Merge with existing actor
                existing = all_actors[actor_id]
                if entity.get('source_doc_id'):
                    existing['documents'].append(entity.get('source_doc_id', ''))
                existing['mentions'] += entity.get('mentions', 1) or 1
                existing['roles'].extend(entity_roles)
                existing['positions'].extend(entity_positions)
                # Keep unique values
                existing['roles'] = list(set(existing['roles']))
                existing['positions'] = list(set(existing['positions']))
            else:
                all_actors[actor_id] = {
                    'actor_id': actor_id,
                    'name': entity.get('name', ''),
                    'actor_type': entity.get('type', 'organization'),
                    'aliases': entity_aliases,
                    'documents': [entity.get('source_doc_id', '')] if entity.get('source_doc_id') else [],
                    'mentions': entity.get('mentions', 1) or 1,
                    'roles': entity_roles,
                    'positions': entity_positions
                }
        
        # Extract relationships between validated actors
        yield {"type": "progress", "message": "Extracting relationships between actors..."}
        
        # Group entities by document for relationship extraction
        entities_by_doc = {}
        for entity in validated_entities:
            doc_id = entity.get('source_doc_id', '')
            if doc_id not in entities_by_doc:
                entities_by_doc[doc_id] = []
            entities_by_doc[doc_id].append(entity)
        
        for doc in documents:
            doc_id = doc.get('doc_id', '')
            doc_entities = entities_by_doc.get(doc_id, [])
            if len(doc_entities) >= 2:
                doc_relationships = self._extract_relationships(doc, doc_entities, context)
                for rel in doc_relationships:
                    rel['source_doc'] = doc_id
                all_relationships.extend(doc_relationships)
        
        yield {
            "type": "consolidating",
            "message": f"Consolidating {len(all_actors)} actors and {len(all_relationships)} relationships..."
        }
        
        # Consolidate relationships (merge duplicates)
        consolidated_rels = self._consolidate_relationships(all_relationships)
        
        # Build Actor objects
        actors = []
        for actor_data in all_actors.values():
            # Find relationships for this actor
            actor_rels = [
                r for r in consolidated_rels
                if self._normalize_name(r.get('source', '')) == actor_data['actor_id']
            ]
            
            actor = Actor(
                actor_id=actor_data['actor_id'],
                name=actor_data['name'],
                actor_type=actor_data['actor_type'],
                aliases=actor_data.get('aliases', []),
                roles=list(set(actor_data.get('roles', []))),
                positions=list(set(actor_data.get('positions', []))),
                documents=list(set(actor_data.get('documents', []))),
                mentions=actor_data.get('mentions', 1),
                relationships=[
                    ActorRelationship(
                        source_actor=r.get('source', ''),
                        target_actor=r.get('target', ''),
                        relationship_type=r.get('type', ''),
                        description=r.get('description', ''),
                        strength=r.get('strength', 'moderate'),
                        source_docs=r.get('source_docs', [])
                    )
                    for r in actor_rels
                ]
            )
            actors.append(actor)
        
        # Sort by mentions (most mentioned first)
        actors.sort(key=lambda a: a.mentions, reverse=True)
        
        # Build network data for visualization
        network = self._build_network(actors, consolidated_rels)
        
        yield {
            "type": "complete",
            "actors": [a.to_dict() for a in actors],
            "relationships": consolidated_rels,
            "network": network,
            "actor_count": len(actors),
            "relationship_count": len(consolidated_rels)
        }
        
        return {
            'actors': actors,
            'relationships': consolidated_rels,
            'network': network
        }
    
    def _validate_entities_batch(self, candidates: List[Dict]) -> List[Dict]:
        """
        Validate candidate entities using LLM to confirm they are real, specific organizations.
        
        This is Pass 2 of the multi-pass extraction - it filters out:
        - Generic groups (vulnerable populations, health workers)
        - Concepts and themes (gender equality, climate change)
        - Abstract categories (private sector, civil society)
        
        Args:
            candidates: List of candidate entity dicts
        
        Returns:
            List of validated entity dicts
        """
        if not candidates:
            return []
        
        # Deduplicate candidates by name first
        seen_names = {}
        unique_candidates = []
        for c in candidates:
            name_lower = c.get('name', '').lower().strip()
            if name_lower and name_lower not in seen_names:
                seen_names[name_lower] = c
                unique_candidates.append(c)
            elif name_lower in seen_names:
                # Merge mentions
                seen_names[name_lower]['mentions'] = (
                    (seen_names[name_lower].get('mentions', 1) or 1) + 
                    (c.get('mentions', 1) or 1)
                )
        
        # Process in batches of 30
        batch_size = 30
        all_validated = []
        
        for i in range(0, len(unique_candidates), batch_size):
            batch = unique_candidates[i:i+batch_size]
            
            # Create list of names for validation
            candidate_names = [c.get('name', '') for c in batch if c.get('name')]
            
            prompt = f"""You are a strict entity validator. Review these candidate entities and determine which ones are REAL, SPECIFIC organizations that actually exist.

CANDIDATES:
{json.dumps(candidate_names, indent=2)}

VALIDATION RULES:
1. KEEP only entities that are:
   - Real, named organizations (WHO, UNICEF, World Bank, Rockefeller Foundation)
   - Specific government bodies (U.S. CDC, Kenya Ministry of Health)
   - Named coalitions or initiatives (G20 Health Working Group, Lancet Countdown)
   - Real research institutions (Johns Hopkins, Harvard School of Public Health)
   - Named individuals with titles (Dr. Tedros Adhanom)

2. REJECT entities that are:
   - Generic groups: "health workers", "vulnerable populations", "member states", "developed countries"
   - Concepts/themes: "gender equality", "human rights", "climate change"
   - Abstract categories: "private sector", "civil society", "local communities"
   - Incomplete names: "Secretary-General" (without naming who)
   - Funding types: "development assistance", "climate finance"
   - Infrastructure: "health facilities", "hospitals"

Return a JSON object with:
{{
  "valid": ["list of entity names that pass validation"],
  "invalid": ["list of entity names that fail validation with reason"]
}}

Be STRICT - when in doubt, reject. Only keep clearly identifiable organizations.
Return ONLY valid JSON."""

            try:
                response = self.bedrock.converse(
                    modelId=self.NOVA_PRO_MODEL,
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                    inferenceConfig={"maxTokens": 2000, "temperature": 0.0}
                )
                
                text = response['output']['message']['content'][0]['text'].strip()
                
                # Parse JSON response
                if "```json" in text:
                    text = text.split("```json")[1].split("```")[0]
                elif "```" in text:
                    text = text.split("```")[1].split("```")[0]
                
                result = json.loads(text.strip())
                valid_names = set(n.lower() for n in result.get('valid', []))
                
                # Keep only validated entities
                for candidate in batch:
                    if candidate.get('name', '').lower() in valid_names:
                        all_validated.append(candidate)
                        
            except Exception as e:
                print(f"Error validating entities batch: {e}")
                # On error, fall back to rule-based filtering
                for candidate in batch:
                    if self._is_valid_actor(candidate.get('name', '')):
                        all_validated.append(candidate)
        
        return all_validated
    
    def _extract_entities(self, doc: Dict, context: str) -> List[Dict]:
        """Extract named entities from a single document."""
        
        doc_text = doc.get('text', '')
        if not doc_text:
            return []
        
        # Truncate if too long
        max_text = 12000
        if len(doc_text) > max_text:
            doc_text = doc_text[:max_text]
        
        prompt = f"""Extract SPECIFIC, NAMED organizations and institutions from this document.

{f"CONTEXT: {context}" if context else ""}

DOCUMENT ({doc.get('filename', 'Unknown')}):
{doc_text}

RULES - Only extract:
1. SPECIFIC NAMED organizations (e.g., "World Health Organization", "Rockefeller Foundation", "G20 Health Working Group")
2. SPECIFIC government bodies with names (e.g., "Kenya Ministry of Health", "U.S. CDC", "European Commission")
3. SPECIFIC named individuals with titles (e.g., "Dr. Tedros Adhanom, WHO Director-General")

DO NOT extract:
- Generic groups ("vulnerable populations", "health workers", "developed countries", "member states")
- Concepts or themes ("gender equality", "human rights", "climate change")
- Abstract categories ("private sector", "civil society", "local communities")
- Funding mechanisms ("development assistance", "climate finance")
- Facilities or infrastructure ("health facilities", "hospitals")

For each SPECIFIC entity, provide:
- name: Official/full name of the specific organization
- type: One of [international_org, government_body, ngo, foundation, research_institution, private_company, coalition, individual]
- aliases: Acronyms or alternative names (e.g., WHO for World Health Organization)
- roles: What roles they play [funder, implementer, advocate, regulator, coordinator, researcher, advisor]
- mentions: Count of mentions in document

Return a JSON array. Extract only REAL, NAMED entities (max 20).
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 3000, "temperature": 0.1}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            return self._parse_json_response(text)
            
        except Exception as e:
            print(f"Error extracting entities from {doc.get('filename')}: {e}")
            return []
    
    def _extract_relationships(
        self, 
        doc: Dict, 
        entities: List[Dict],
        context: str
    ) -> List[Dict]:
        """Extract relationships between entities in a document."""
        
        if len(entities) < 2:
            return []
        
        entity_names = [e.get('name', '') for e in entities[:20]]
        
        doc_text = doc.get('text', '')[:8000]
        
        prompt = f"""Identify relationships between these actors based on the document.

ACTORS: {', '.join(entity_names)}

{f"CONTEXT: {context}" if context else ""}

DOCUMENT EXCERPT:
{doc_text}

For each relationship found, provide:
- source: Actor name (from the list above)
- target: Actor name (from the list above)
- type: One of [partners_with, funds, opposes, regulates, member_of, leads, supports, advises, collaborates_with, competes_with]
- description: Brief description of the relationship
- strength: strong/moderate/weak

Only include relationships that are explicitly stated or strongly implied in the document.
Return a JSON array of relationships (max 20).
Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 2000, "temperature": 0.1}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            return self._parse_json_response(text)
            
        except Exception as e:
            print(f"Error extracting relationships: {e}")
            return []
    
    def _consolidate_relationships(self, relationships: List[Dict]) -> List[Dict]:
        """Consolidate duplicate relationships."""
        
        consolidated = {}
        
        for rel in relationships:
            # Create a key for the relationship
            source = self._normalize_name(rel.get('source', ''))
            target = self._normalize_name(rel.get('target', ''))
            rel_type = rel.get('type', '')
            
            key = f"{source}|{target}|{rel_type}"
            
            if key in consolidated:
                # Merge: add source doc, keep strongest strength
                existing = consolidated[key]
                existing['source_docs'].append(rel.get('source_doc', ''))
                existing['source_docs'] = list(set(existing['source_docs']))
                
                # Upgrade strength if new one is stronger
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
    
    def _build_network(
        self, 
        actors: List[Actor], 
        relationships: List[Dict]
    ) -> Dict:
        """Build network data for visualization."""
        
        nodes = []
        for actor in actors:
            nodes.append({
                'id': actor.actor_id,
                'label': actor.name,
                'type': actor.actor_type,
                'size': min(10 + actor.mentions * 2, 50),  # Scale by mentions, max 50
                'documents': len(actor.documents),
                'mentions': actor.mentions
            })
        
        edges = []
        edge_id = 0
        for rel in relationships:
            source_id = self._normalize_name(rel.get('source', ''))
            target_id = self._normalize_name(rel.get('target', ''))
            
            # Only include edges where both nodes exist
            node_ids = {n['id'] for n in nodes}
            if source_id in node_ids and target_id in node_ids:
                edges.append({
                    'id': f"edge-{edge_id}",
                    'source': source_id,
                    'target': target_id,
                    'type': rel.get('type', ''),
                    'label': rel.get('type', '').replace('_', ' '),
                    'weight': {'strong': 3, 'moderate': 2, 'weak': 1}.get(
                        rel.get('strength', 'moderate'), 2
                    )
                })
                edge_id += 1
        
        return {
            'nodes': nodes,
            'edges': edges,
            'stats': {
                'total_nodes': len(nodes),
                'total_edges': len(edges),
                'node_types': self._count_by_key(nodes, 'type'),
                'edge_types': self._count_by_key(edges, 'type')
            }
        }
    
    # Invalid actor names to filter out (generic groups, concepts, themes)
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
        'low-income populations', 'low income populations', 'affected populations',
        'cross cutting priority', 'cross-cutting priority', 'funding mechanism',
        'general public', 'population', 'patients', 'beneficiaries',
        'stakeholders', 'partners', 'donors', 'implementers', 'researchers',
        'workforce', 'staff', 'personnel', 'experts', 'specialists',
        'infrastructure', 'supply chains', 'data systems', 'surveillance systems',
    }
    
    def _is_valid_actor(self, name: str) -> bool:
        """Check if the actor name is a valid specific entity."""
        if not name:
            return False
        name_lower = name.lower().strip()
        # Check against invalid list
        if name_lower in self.INVALID_ACTORS:
            return False
        # Filter out very short names (likely abbreviations without context)
        if len(name_lower) < 3:
            return False
        # Filter out names that are just common words
        common_words = {'the', 'and', 'for', 'with', 'from', 'other', 'all', 'new'}
        if name_lower in common_words:
            return False
        return True
    
    def _normalize_name(self, name: str) -> str:
        """Normalize actor name to create consistent ID, using entity resolution."""
        if not name:
            return ""
        
        # First try entity resolution for known aliases (e.g., "WHO" -> "world_health_organization")
        canonical = entity_resolver.resolve(name)
        if canonical != name:
            # Known entity - return canonical form
            return canonical
        
        # Otherwise, normalize manually
        normalized = name.lower()
        normalized = re.sub(r'[^a-z0-9\s]', '', normalized)
        normalized = re.sub(r'\s+', '_', normalized.strip())
        return normalized[:50]  # Limit length
    
    def _get_display_name(self, canonical_id: str, original_name: str = "") -> str:
        """Get display name for an actor, preferring canonical names."""
        display = entity_resolver.get_canonical_name(canonical_id)
        if display != canonical_id.replace('_', ' ').title():
            return display
        return original_name or canonical_id.replace('_', ' ').title()
    
    def _count_by_key(self, items: List[Dict], key: str) -> Dict[str, int]:
        """Count items by a key value."""
        counts = defaultdict(int)
        for item in items:
            val = item.get(key, 'unknown')
            counts[val] += 1
        return dict(counts)
    
    def _parse_json_response(self, text: str) -> List[Dict]:
        """Parse JSON from LLM response."""
        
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


def run_actor_mapping(
    bedrock_runtime,
    documents: List[Dict],
    context: str = ""
) -> Generator[Dict, None, Dict]:
    """
    Convenience function to run actor mapping.
    
    Args:
        bedrock_runtime: Boto3 Bedrock runtime client
        documents: List of document dicts
        context: Analysis context
    
    Yields:
        Progress events
    
    Returns:
        Dict with actors, relationships, network
    """
    mapper = ActorMapper(bedrock_runtime)
    return mapper.extract_actors(documents=documents, context=context)

