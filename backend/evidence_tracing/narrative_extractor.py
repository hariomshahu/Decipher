"""
Narrative Extractor
Extracts key evidence narratives from source documents using multi-pass LLM analysis.

Features:
- Multi-pass extraction for high accuracy
- Narrative consolidation and deduplication
- Theme and actor extraction
- Embedding generation for semantic search
- Citation verification for accuracy (NEW)
"""

import json
import re
from typing import List, Dict, Generator, Optional, Any
from datetime import datetime

from .models import (
    Narrative, generate_narrative_id
)
from .citation_verifier import CitationVerifier


class NarrativeExtractor:
    """
    Extract and structure key narratives from source documents.
    
    Uses a 3-pass approach:
    1. Initial extraction - identify candidate narratives from each document
    2. Consolidation - merge similar narratives, identify themes
    3. Enrichment - add context, actors, traceability hints
    """
    
    # Models
    NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
    TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"
    EMBEDDING_DIMENSION = 1024
    
    def __init__(self, bedrock_runtime, pinecone_index=None):
        """
        Initialize the narrative extractor.
        
        Args:
            bedrock_runtime: Boto3 Bedrock runtime client
            pinecone_index: Optional Pinecone index for storing embeddings
        """
        self.bedrock = bedrock_runtime
        self.index = pinecone_index
        self.verifier = CitationVerifier(bedrock_runtime)
    
    def extract_narratives(
        self,
        documents: List[Dict],
        context: str = "",
        max_narratives: int = 20,
        project_description: str = ""
    ) -> Generator[Dict, None, List[Narrative]]:
        """
        Extract key narratives from source documents.
        
        Args:
            documents: List of document dicts with 'doc_id', 'filename', 'text'
            context: Additional context about the analysis
            max_narratives: Maximum number of narratives to extract
            project_description: Description of the project for context
        
        Yields:
            Progress events for SSE streaming
        
        Returns:
            List of Narrative objects
        """
        yield {"type": "start", "message": "Starting narrative extraction..."}
        
        if not documents:
            yield {"type": "error", "message": "No documents provided"}
            return []
        
        # Build context string
        full_context = self._build_context(context, project_description)
        
        # Pass 1: Extract candidate narratives from each document
        candidates = []
        for i, doc in enumerate(documents):
            yield {
                "type": "progress",
                "step": "extraction",
                "current": i + 1,
                "total": len(documents),
                "message": f"Analyzing {doc.get('filename', 'document')}..."
            }
            
            doc_narratives = self._extract_from_document(doc, full_context)
            candidates.extend(doc_narratives)
            
            yield {
                "type": "extraction_result",
                "document": doc.get('filename'),
                "narratives_found": len(doc_narratives)
            }
        
        if not candidates:
            yield {"type": "warning", "message": "No narratives found in documents"}
            return []
        
        yield {
            "type": "progress",
            "step": "consolidation",
            "message": f"Found {len(candidates)} candidate narratives. Consolidating..."
        }
        
        # Pass 2: Consolidate and deduplicate
        consolidated = self._consolidate_narratives(candidates, max_narratives)
        
        yield {
            "type": "progress",
            "step": "enrichment",
            "message": f"Enriching {len(consolidated)} narratives..."
        }
        
        # Pass 3: Enrich with themes, actors, traceability hints
        enriched = self._enrich_narratives(consolidated, full_context)
        
        yield {
            "type": "progress",
            "step": "verification",
            "message": "Verifying citations against source documents..."
        }
        
        # Pass 4: Verify citations (NEW)
        doc_texts = {d.get('doc_id', ''): d.get('text', '') for d in documents}
        # Also map by filename
        for d in documents:
            doc_texts[d.get('filename', '')] = d.get('text', '')
        
        verified_narratives = self._verify_citations(enriched, doc_texts)
        
        yield {
            "type": "verification_complete",
            "verified_count": len([n for n in verified_narratives if n.get('verified', False)]),
            "total_count": len(verified_narratives)
        }
        
        yield {
            "type": "progress",
            "step": "embedding",
            "message": "Generating embeddings for semantic search..."
        }
        
        # Generate embeddings for semantic search
        narratives = []
        for i, raw_narrative in enumerate(verified_narratives):
            yield {
                "type": "embedding_progress",
                "current": i + 1,
                "total": len(verified_narratives)
            }
            
            # Create Narrative object
            narrative = Narrative(
                narrative_id=generate_narrative_id(),
                source_doc_id=raw_narrative.get('source_doc_id', ''),
                source_doc_name=raw_narrative.get('source_filename', ''),
                text=raw_narrative.get('text', ''),
                source_quote=raw_narrative.get('source_quote', ''),
                quote_location=raw_narrative.get('quote_location', ''),
                themes=raw_narrative.get('themes', []),
                actors=raw_narrative.get('actors', []),
                policy_areas=raw_narrative.get('policy_areas', []),
                evidence_type=raw_narrative.get('evidence_type', ''),
                traceability_hints=raw_narrative.get('traceability_hints', []),
                confidence=raw_narrative.get('confidence', 'medium'),
                confidence_score=raw_narrative.get('confidence_score', 0.5),
                verified=raw_narrative.get('verified', False),
                verification_status=raw_narrative.get('verification_status', 'pending'),
                quote_match_score=raw_narrative.get('quote_match_score', 0.0),
                verification_notes=raw_narrative.get('verification_notes', ''),
                embedding=self._get_embedding(raw_narrative.get('text', ''))
            )
            narratives.append(narrative)
        
        yield {
            "type": "complete",
            "narratives": [n.to_dict() for n in narratives],
            "count": len(narratives)
        }
        
        return narratives
    
    def _build_context(self, context: str, project_description: str) -> str:
        """Build full context string for LLM prompts."""
        parts = []
        if project_description:
            parts.append(f"PROJECT: {project_description}")
        if context:
            parts.append(f"CONTEXT: {context}")
        return "\n".join(parts) if parts else ""
    
    def _extract_from_document(self, doc: Dict, context: str) -> List[Dict]:
        """Extract narratives from a single document."""
        
        doc_text = doc.get('text', '')
        if not doc_text:
            return []
        
        # Truncate if too long
        max_text = 15000
        if len(doc_text) > max_text:
            doc_text = doc_text[:max_text] + "\n\n[Document truncated...]"
        
        prompt = f"""Analyze this document and extract key evidence narratives with MANDATORY citations.

{context}

DOCUMENT ({doc.get('filename', 'Unknown')}):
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
- source_quote: MANDATORY - Direct quote EXACTLY AS IT APPEARS in the document (copy-paste the exact words, 1-3 sentences). This quote MUST exist in the document text above.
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

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 4000, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            narratives = self._parse_json_response(text)
            
            # Add source document info
            for n in narratives:
                n['source_doc_id'] = doc.get('doc_id', '')
                n['source_filename'] = doc.get('filename', '')
            
            return narratives
            
        except Exception as e:
            print(f"Error extracting narratives from {doc.get('filename')}: {e}")
            return []
    
    def _consolidate_narratives(
        self, 
        candidates: List[Dict], 
        max_narratives: int
    ) -> List[Dict]:
        """Consolidate similar narratives and remove duplicates."""
        
        if len(candidates) <= max_narratives:
            # If we have few candidates, just add IDs and return
            for i, c in enumerate(candidates):
                c['id'] = f"N{i+1}"
            return candidates
        
        # For many candidates, use LLM to consolidate
        # Process in batches if needed
        batch_size = 40
        all_consolidated = []
        
        for i in range(0, len(candidates), batch_size):
            batch = candidates[i:i+batch_size]
            
            prompt = f"""You have {len(batch)} candidate narratives from multiple documents.

TASK: Consolidate into distinct, non-overlapping narratives.

CANDIDATES:
{json.dumps(batch, indent=2, default=str)}

INSTRUCTIONS:
1. Identify narratives that express the same core message
2. Merge similar narratives, keeping the strongest version
3. Note which source documents support each narrative
4. Remove near-duplicates
5. Ensure each final narrative is distinct

Return JSON array with consolidated narratives, each containing:
- id: Unique identifier (e.g., "N1", "N2")
- text: The consolidated narrative
- themes: Combined themes (max 5)
- source_docs: List of supporting document IDs
- source_quote: Best supporting quote
- confidence: High/Medium/Low based on source consistency

Return ONLY valid JSON, no markdown formatting."""

            try:
                response = self.bedrock.converse(
                    modelId=self.NOVA_PRO_MODEL,
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                    inferenceConfig={"maxTokens": 4000, "temperature": 0.1}
                )
                
                text = response['output']['message']['content'][0]['text'].strip()
                consolidated = self._parse_json_response(text)
                all_consolidated.extend(consolidated)
                
            except Exception as e:
                print(f"Error consolidating narratives: {e}")
                # Fallback: just add IDs to batch
                for j, c in enumerate(batch):
                    c['id'] = f"N{len(all_consolidated) + j + 1}"
                all_consolidated.extend(batch)
        
        # If still too many, take the top ones
        if len(all_consolidated) > max_narratives:
            # Sort by confidence if available
            def confidence_score(n):
                conf = n.get('confidence', 'medium').lower()
                return {'high': 3, 'medium': 2, 'low': 1}.get(conf, 2)
            
            all_consolidated.sort(key=confidence_score, reverse=True)
            all_consolidated = all_consolidated[:max_narratives]
        
        return all_consolidated
    
    def _enrich_narratives(
        self, 
        narratives: List[Dict], 
        context: str
    ) -> List[Dict]:
        """Enrich narratives with additional analysis."""
        
        if not narratives:
            return []
        
        prompt = f"""Enrich these narratives with additional analysis for evidence tracing.

{context}

NARRATIVES:
{json.dumps(narratives, indent=2, default=str)}

For each narrative, add or improve:
1. actors: All organizations, institutions, and key figures referenced (be comprehensive)
2. policy_areas: Specific policy domains (e.g., "climate finance", "health systems", "food security")
3. evidence_type: What kind of evidence supports this (data, case_study, expert_opinion, policy_statement, research_finding)
4. traceability_hints: 5-10 keywords/phrases to search for when tracing this narrative in other documents
5. themes: Refine the themes list (3-5 specific themes)

Return the enriched narratives as a JSON array.
Each narrative should have: id, text, source_quote, themes, actors, policy_areas, evidence_type, traceability_hints, confidence

Return ONLY valid JSON, no markdown formatting."""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 4000, "temperature": 0.2}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            enriched = self._parse_json_response(text)
            
            # Merge enriched data back with original (in case some fields were lost)
            for i, enriched_n in enumerate(enriched):
                if i < len(narratives):
                    original = narratives[i]
                    # Keep original fields if not in enriched
                    for key in original:
                        if key not in enriched_n:
                            enriched_n[key] = original[key]
            
            return enriched
            
        except Exception as e:
            print(f"Error enriching narratives: {e}")
            return narratives  # Return original if enrichment fails
    
    def _verify_citations(
        self,
        narratives: List[Dict],
        doc_texts: Dict[str, str]
    ) -> List[Dict]:
        """
        Verify that narrative citations exist in source documents.
        
        Args:
            narratives: List of narrative dicts with source_quote
            doc_texts: Dict mapping doc_id/filename to document text
        
        Returns:
            List of narratives with verification fields added
        """
        verified_narratives = []
        
        for narrative in narratives:
            # Get source document text
            source_doc_id = narrative.get('source_doc_id', '')
            source_filename = narrative.get('source_filename', '')
            source_text = doc_texts.get(source_doc_id) or doc_texts.get(source_filename, '')
            
            if source_text:
                result = self.verifier.verify_narrative(
                    narrative_text=narrative.get('text', ''),
                    source_quote=narrative.get('source_quote', ''),
                    source_text=source_text,
                    source_doc_name=source_filename
                )
                
                narrative['verified'] = result.verified
                narrative['verification_status'] = 'verified' if result.verified else 'unverified'
                narrative['quote_match_score'] = result.match_score
                narrative['confidence_score'] = result.confidence_score
                narrative['verification_notes'] = result.notes
                
                # Update text confidence label based on verification
                if result.confidence_score >= 0.8:
                    narrative['confidence'] = 'high'
                elif result.confidence_score >= 0.5:
                    narrative['confidence'] = 'medium'
                else:
                    narrative['confidence'] = 'low'
                
                # If we found a better matching text, optionally update the quote
                if result.matched_text and result.match_score >= 0.8:
                    narrative['verified_quote'] = result.matched_text
            else:
                # No source text available
                narrative['verified'] = False
                narrative['verification_status'] = 'unverified'
                narrative['quote_match_score'] = 0.0
                narrative['confidence_score'] = 0.3
                narrative['confidence'] = 'low'
                narrative['verification_notes'] = 'Source document text not available for verification'
            
            verified_narratives.append(narrative)
        
        return verified_narratives
    
    def _get_embedding(self, text: str) -> List[float]:
        """Generate embedding for text using Titan."""
        
        if not text:
            return []
        
        try:
            body = json.dumps({
                "inputText": text[:8000],
                "dimensions": self.EMBEDDING_DIMENSION,
                "normalize": True
            })
            
            response = self.bedrock.invoke_model(
                modelId=self.TITAN_EMBED_MODEL,
                contentType='application/json',
                accept='application/json',
                body=body
            )
            
            response_body = json.loads(response['body'].read())
            return response_body.get('embedding', [])
            
        except Exception as e:
            print(f"Error generating embedding: {e}")
            return []
    
    def _parse_json_response(self, text: str) -> List[Dict]:
        """Parse JSON from LLM response, handling markdown formatting."""
        
        # Remove markdown code blocks if present
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0]
        elif "```" in text:
            text = text.split("```")[1].split("```")[0]
        
        # Clean up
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
            print(f"Text was: {text[:500]}...")
            return []
    
    def store_narrative_embeddings(
        self,
        narratives: List[Narrative],
        namespace: str
    ) -> bool:
        """
        Store narrative embeddings in Pinecone for later search.
        
        Args:
            narratives: List of Narrative objects with embeddings
            namespace: Pinecone namespace for this project
        
        Returns:
            True if successful
        """
        if not self.index:
            print("No Pinecone index configured")
            return False
        
        try:
            vectors = []
            for narrative in narratives:
                if narrative.embedding:
                    vectors.append({
                        'id': f"nar-{narrative.narrative_id}",
                        'values': narrative.embedding,
                        'metadata': {
                            'narrative_id': narrative.narrative_id,
                            'text': narrative.text[:1000],  # Truncate for metadata
                            'themes': narrative.themes,
                            'actors': narrative.actors,
                            'source_doc_id': narrative.source_doc_id,
                            'type': 'narrative'
                        }
                    })
            
            if vectors:
                # Upsert in batches of 100
                batch_size = 100
                for i in range(0, len(vectors), batch_size):
                    batch = vectors[i:i+batch_size]
                    self.index.upsert(vectors=batch, namespace=namespace)
            
            return True
            
        except Exception as e:
            print(f"Error storing embeddings: {e}")
            return False


def run_narrative_extraction(
    bedrock_runtime,
    documents: List[Dict],
    context: str = "",
    project_description: str = "",
    max_narratives: int = 20
) -> Generator[Dict, None, List[Narrative]]:
    """
    Convenience function to run narrative extraction.
    
    Args:
        bedrock_runtime: Boto3 Bedrock runtime client
        documents: List of document dicts
        context: Analysis context
        project_description: Project description
        max_narratives: Maximum narratives to extract
    
    Yields:
        Progress events
    
    Returns:
        List of Narrative objects
    """
    extractor = NarrativeExtractor(bedrock_runtime)
    return extractor.extract_narratives(
        documents=documents,
        context=context,
        project_description=project_description,
        max_narratives=max_narratives
    )

