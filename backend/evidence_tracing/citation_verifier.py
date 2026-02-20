"""
Citation Verifier
Verifies that extracted narratives and quotes actually exist in source documents.

This module provides a multi-step verification process:
1. Exact text match search
2. Fuzzy/semantic match fallback  
3. Confidence scoring based on match quality

Features:
- Exact quote verification
- Fuzzy matching with configurable threshold
- Confidence score calculation
- Batch verification for efficiency
"""

import re
import json
from typing import List, Dict, Tuple, Optional
from difflib import SequenceMatcher
from dataclasses import dataclass


@dataclass
class VerificationResult:
    """Result of verifying a citation"""
    verified: bool
    match_score: float              # 0.0-1.0
    matched_text: str               # The text that was matched
    match_location: str             # Where in document
    verification_method: str        # exact, fuzzy, semantic, llm
    confidence_score: float         # Overall confidence 0.0-1.0
    notes: str = ""


class CitationVerifier:
    """
    Verifies citations against source documents.
    
    Uses multiple verification strategies:
    1. Exact match - quote appears verbatim
    2. Fuzzy match - quote is similar (handles OCR errors, minor variations)
    3. Semantic match - meaning is same even if words differ
    """
    
    # Thresholds for different match types
    EXACT_MATCH_THRESHOLD = 0.95
    FUZZY_MATCH_THRESHOLD = 0.80
    SEMANTIC_MATCH_THRESHOLD = 0.75
    
    def __init__(self, bedrock_runtime=None):
        """
        Initialize the citation verifier.
        
        Args:
            bedrock_runtime: Optional Boto3 Bedrock client for semantic verification
        """
        self.bedrock = bedrock_runtime
        self.NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    
    def verify_quote(
        self,
        quote: str,
        source_text: str,
        source_doc_name: str = ""
    ) -> VerificationResult:
        """
        Verify a quote exists in the source document.
        
        Args:
            quote: The quote to verify
            source_text: Full text of source document
            source_doc_name: Name of source document
        
        Returns:
            VerificationResult with match details
        """
        if not quote or not source_text:
            return VerificationResult(
                verified=False,
                match_score=0.0,
                matched_text="",
                match_location="",
                verification_method="none",
                confidence_score=0.0,
                notes="Empty quote or source text"
            )
        
        # Normalize texts for comparison
        quote_normalized = self._normalize_text(quote)
        source_normalized = self._normalize_text(source_text)
        
        # Step 1: Try exact match
        if quote_normalized in source_normalized:
            location = self._find_location(quote, source_text)
            return VerificationResult(
                verified=True,
                match_score=1.0,
                matched_text=quote,
                match_location=location,
                verification_method="exact",
                confidence_score=0.95,
                notes="Exact match found"
            )
        
        # Step 2: Try fuzzy match on chunks
        best_match = self._fuzzy_search(quote_normalized, source_text)
        
        if best_match['score'] >= self.EXACT_MATCH_THRESHOLD:
            return VerificationResult(
                verified=True,
                match_score=best_match['score'],
                matched_text=best_match['text'],
                match_location=best_match['location'],
                verification_method="fuzzy_high",
                confidence_score=0.90,
                notes=f"High-confidence fuzzy match ({best_match['score']:.2f})"
            )
        
        if best_match['score'] >= self.FUZZY_MATCH_THRESHOLD:
            return VerificationResult(
                verified=True,
                match_score=best_match['score'],
                matched_text=best_match['text'],
                match_location=best_match['location'],
                verification_method="fuzzy",
                confidence_score=0.70,
                notes=f"Fuzzy match ({best_match['score']:.2f})"
            )
        
        # Step 3: Try semantic verification with LLM if available
        if self.bedrock and best_match['score'] >= 0.5:
            semantic_result = self._semantic_verify(quote, best_match['text'], source_doc_name)
            if semantic_result['verified']:
                return VerificationResult(
                    verified=True,
                    match_score=best_match['score'],
                    matched_text=best_match['text'],
                    match_location=best_match['location'],
                    verification_method="semantic",
                    confidence_score=0.60,
                    notes=f"Semantic match verified by LLM: {semantic_result['reasoning']}"
                )
        
        # No match found
        return VerificationResult(
            verified=False,
            match_score=best_match['score'] if best_match else 0.0,
            matched_text=best_match['text'] if best_match else "",
            match_location="",
            verification_method="none",
            confidence_score=max(0.1, best_match['score'] * 0.3) if best_match else 0.1,
            notes=f"No match found. Best similarity: {best_match['score']:.2f}" if best_match else "No match found"
        )
    
    def verify_narrative(
        self,
        narrative_text: str,
        source_quote: str,
        source_text: str,
        source_doc_name: str = ""
    ) -> VerificationResult:
        """
        Verify a narrative's source quote and assess overall confidence.
        
        Args:
            narrative_text: The extracted narrative claim
            source_quote: The supporting quote
            source_text: Full source document text
            source_doc_name: Document name
        
        Returns:
            VerificationResult
        """
        # If there's a source quote, verify it
        if source_quote:
            quote_result = self.verify_quote(source_quote, source_text, source_doc_name)
            
            # Adjust confidence based on whether narrative claim matches quote
            if quote_result.verified:
                claim_in_quote = self._check_claim_supported(narrative_text, source_quote)
                if claim_in_quote:
                    quote_result.confidence_score = min(0.95, quote_result.confidence_score + 0.1)
                    quote_result.notes += " | Claim supported by quote"
                else:
                    quote_result.confidence_score = max(0.3, quote_result.confidence_score - 0.2)
                    quote_result.notes += " | Warning: Claim may not be fully supported by quote"
            
            return quote_result
        
        # No source quote - search for narrative text directly
        return self.verify_quote(narrative_text, source_text, source_doc_name)
    
    def batch_verify(
        self,
        narratives: List[Dict],
        documents: Dict[str, str]  # doc_id -> text
    ) -> List[Dict]:
        """
        Verify multiple narratives against their source documents.
        
        Args:
            narratives: List of narrative dicts with source_doc_id, text, source_quote
            documents: Dict mapping doc_id to document text
        
        Returns:
            List of narratives with verification fields added
        """
        results = []
        
        for narrative in narratives:
            doc_id = narrative.get('source_doc_id', '')
            source_text = documents.get(doc_id, '')
            
            if not source_text:
                # Try to find by filename
                doc_name = narrative.get('source_doc_name', '') or narrative.get('source_filename', '')
                for did, text in documents.items():
                    if doc_name and doc_name.lower() in did.lower():
                        source_text = text
                        break
            
            if source_text:
                result = self.verify_narrative(
                    narrative_text=narrative.get('text', ''),
                    source_quote=narrative.get('source_quote', ''),
                    source_text=source_text,
                    source_doc_name=narrative.get('source_doc_name', '')
                )
                
                narrative['verified'] = result.verified
                narrative['verification_status'] = 'verified' if result.verified else 'unverified'
                narrative['quote_match_score'] = result.match_score
                narrative['confidence_score'] = result.confidence_score
                narrative['verification_notes'] = result.notes
                narrative['matched_text'] = result.matched_text
                
                # Update text confidence label
                if result.confidence_score >= 0.8:
                    narrative['confidence'] = 'high'
                elif result.confidence_score >= 0.5:
                    narrative['confidence'] = 'medium'
                else:
                    narrative['confidence'] = 'low'
            else:
                narrative['verified'] = False
                narrative['verification_status'] = 'unverified'
                narrative['quote_match_score'] = 0.0
                narrative['confidence_score'] = 0.2
                narrative['confidence'] = 'low'
                narrative['verification_notes'] = 'Source document text not available'
            
            results.append(narrative)
        
        return results
    
    def _normalize_text(self, text: str) -> str:
        """Normalize text for comparison."""
        # Lowercase
        text = text.lower()
        # Remove extra whitespace
        text = ' '.join(text.split())
        # Remove common punctuation variations
        text = re.sub(r'[""''`]', '"', text)
        text = re.sub(r'[–—]', '-', text)
        return text
    
    def _fuzzy_search(self, quote: str, source_text: str) -> Dict:
        """
        Search for fuzzy matches of quote in source text.
        Returns best match with score and location.
        """
        best_match = {'score': 0.0, 'text': '', 'location': ''}
        
        # Split source into overlapping windows
        words = source_text.split()
        quote_words = len(quote.split())
        window_size = max(quote_words, 20)  # At least 20 words
        
        for i in range(0, len(words) - window_size + 1, 5):  # Step by 5 words
            window = ' '.join(words[i:i + window_size])
            window_normalized = self._normalize_text(window)
            
            # Calculate similarity
            score = SequenceMatcher(None, quote, window_normalized).ratio()
            
            if score > best_match['score']:
                best_match = {
                    'score': score,
                    'text': window,
                    'location': f"words {i}-{i+window_size}"
                }
        
        # Also try sentence-level matching
        sentences = re.split(r'[.!?]\s+', source_text)
        for i, sentence in enumerate(sentences):
            if len(sentence) < 20:
                continue
            
            sentence_normalized = self._normalize_text(sentence)
            score = SequenceMatcher(None, quote, sentence_normalized).ratio()
            
            if score > best_match['score']:
                best_match = {
                    'score': score,
                    'text': sentence,
                    'location': f"sentence {i+1}"
                }
        
        return best_match
    
    def _find_location(self, quote: str, source_text: str) -> str:
        """Find the location of a quote in source text."""
        # Simple word position
        quote_start = source_text.lower().find(quote.lower()[:50])
        if quote_start >= 0:
            # Count approximate paragraph/section
            preceding_text = source_text[:quote_start]
            para_count = preceding_text.count('\n\n') + 1
            return f"paragraph ~{para_count}"
        return "location unknown"
    
    def _check_claim_supported(self, claim: str, quote: str) -> bool:
        """Check if the claim is reasonably supported by the quote."""
        claim_normalized = self._normalize_text(claim)
        quote_normalized = self._normalize_text(quote)
        
        # Check for key phrase overlap
        claim_words = set(claim_normalized.split())
        quote_words = set(quote_normalized.split())
        
        # Remove common words
        stopwords = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been', 
                    'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will',
                    'would', 'could', 'should', 'may', 'might', 'must', 'shall',
                    'can', 'need', 'to', 'of', 'in', 'for', 'on', 'with', 'at',
                    'by', 'from', 'as', 'and', 'or', 'but', 'if', 'then', 'that',
                    'this', 'these', 'those', 'it', 'its'}
        
        claim_keywords = claim_words - stopwords
        quote_keywords = quote_words - stopwords
        
        if not claim_keywords:
            return True
        
        overlap = len(claim_keywords & quote_keywords) / len(claim_keywords)
        return overlap >= 0.4
    
    def _semantic_verify(self, claim: str, candidate_text: str, doc_name: str) -> Dict:
        """Use LLM to verify semantic equivalence."""
        if not self.bedrock:
            return {'verified': False, 'reasoning': 'LLM not available'}
        
        prompt = f"""Determine if the following claim is supported by the source text.

CLAIM: {claim}

SOURCE TEXT: {candidate_text}

DOCUMENT: {doc_name}

Respond with JSON:
{{
  "supported": true/false,
  "reasoning": "Brief explanation"
}}

Be strict - only return true if the source text clearly supports the claim.
Return ONLY valid JSON."""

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
            return {
                'verified': result.get('supported', False),
                'reasoning': result.get('reasoning', '')
            }
            
        except Exception as e:
            print(f"Semantic verification error: {e}")
            return {'verified': False, 'reasoning': f'Verification failed: {str(e)}'}


# ==========================================
# ENTITY RESOLUTION
# ==========================================

class EntityResolver:
    """
    Resolves entity aliases to canonical names.
    Prevents duplicate actors like "WHO" and "World Health Organization".
    """
    
    # Known entity aliases
    ENTITY_ALIASES = {
        'world_health_organization': [
            'WHO', 'World Health Organization', 'W.H.O.', 'World Health Organisation'
        ],
        'united_nations': [
            'UN', 'United Nations', 'U.N.'
        ],
        'united_nations_development_programme': [
            'UNDP', 'United Nations Development Programme', 'UN Development Programme'
        ],
        'united_nations_environment_programme': [
            'UNEP', 'United Nations Environment Programme', 'UN Environment'
        ],
        'united_nations_childrens_fund': [
            'UNICEF', "United Nations Children's Fund", 'UN Children Fund'
        ],
        'world_bank': [
            'World Bank', 'World Bank Group', 'IBRD', 'International Bank for Reconstruction and Development'
        ],
        'international_monetary_fund': [
            'IMF', 'International Monetary Fund'
        ],
        'g20': [
            'G20', 'G-20', 'Group of Twenty', 'Group of 20'
        ],
        'g7': [
            'G7', 'G-7', 'Group of Seven', 'Group of 7'
        ],
        'european_union': [
            'EU', 'European Union', 'European Commission', 'E.U.'
        ],
        'african_union': [
            'AU', 'African Union', 'A.U.'
        ],
        'intergovernmental_panel_on_climate_change': [
            'IPCC', 'Intergovernmental Panel on Climate Change'
        ],
        'green_climate_fund': [
            'GCF', 'Green Climate Fund'
        ],
        'global_environment_facility': [
            'GEF', 'Global Environment Facility'
        ],
        'rockefeller_foundation': [
            'Rockefeller Foundation', 'The Rockefeller Foundation', 'RF'
        ],
        'gates_foundation': [
            'Gates Foundation', 'Bill & Melinda Gates Foundation', 'Bill and Melinda Gates Foundation', 'BMGF'
        ],
        'centers_for_disease_control': [
            'CDC', 'Centers for Disease Control', 'Centers for Disease Control and Prevention', 'US CDC'
        ],
        'food_and_agriculture_organization': [
            'FAO', 'Food and Agriculture Organization'
        ],
        'international_labour_organization': [
            'ILO', 'International Labour Organization', 'International Labor Organization'
        ],
    }
    
    def __init__(self):
        # Build reverse lookup
        self._alias_to_canonical = {}
        for canonical, aliases in self.ENTITY_ALIASES.items():
            for alias in aliases:
                self._alias_to_canonical[alias.lower()] = canonical
    
    def resolve(self, name: str) -> str:
        """
        Resolve an entity name to its canonical form.
        
        Args:
            name: Entity name to resolve
        
        Returns:
            Canonical name or original if not found
        """
        if not name:
            return name
        
        name_lower = name.lower().strip()
        
        # Direct lookup
        if name_lower in self._alias_to_canonical:
            return self._alias_to_canonical[name_lower]
        
        # Try without common prefixes/suffixes
        cleaned = re.sub(r'^(the\s+)', '', name_lower)
        if cleaned in self._alias_to_canonical:
            return self._alias_to_canonical[cleaned]
        
        return name
    
    def get_canonical_name(self, canonical_id: str) -> str:
        """Get the display name for a canonical ID."""
        # Return first alias as display name
        if canonical_id in self.ENTITY_ALIASES:
            return self.ENTITY_ALIASES[canonical_id][0]
        return canonical_id.replace('_', ' ').title()
    
    def are_same_entity(self, name1: str, name2: str) -> bool:
        """Check if two names refer to the same entity."""
        return self.resolve(name1) == self.resolve(name2)


# Singleton instance
entity_resolver = EntityResolver()

