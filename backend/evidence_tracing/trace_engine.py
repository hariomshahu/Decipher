"""
Trace Engine
Traces extracted narratives across target document collections using
hybrid semantic + keyword search with LLM verification.

Features:
- Hybrid search (semantic + keyword)
- Reciprocal Rank Fusion
- LLM-based match verification
- Trace matrix generation
"""

import json
from typing import List, Dict, Generator, Optional, Tuple
from collections import defaultdict
from datetime import datetime

from .models import (
    Narrative, NarrativeTrace, MatchType,
    generate_trace_id
)


class TraceEngine:
    """
    Trace narratives across target documents.
    
    Uses a multi-stage approach:
    1. Semantic search using narrative embeddings
    2. Keyword search using traceability hints
    3. Hybrid fusion of results
    4. LLM verification of top matches
    """
    
    NOVA_PRO_MODEL = "eu.amazon.nova-pro-v1:0"
    TITAN_EMBED_MODEL = "amazon.titan-embed-text-v2:0"
    EMBEDDING_DIMENSION = 1024
    
    # Match type thresholds (for non-LLM classification)
    MATCH_THRESHOLDS = {
        MatchType.EXACT: 0.92,
        MatchType.PARAPHRASE: 0.82,
        MatchType.THEME_REFERENCE: 0.72,
        MatchType.INDIRECT: 0.62,
    }
    
    def __init__(self, bedrock_runtime, pinecone_index):
        """
        Initialize the trace engine.
        
        Args:
            bedrock_runtime: Boto3 Bedrock runtime client
            pinecone_index: Pinecone index for search
        """
        self.bedrock = bedrock_runtime
        self.index = pinecone_index
    
    def trace_narrative(
        self,
        narrative: Narrative,
        target_namespaces: List[Dict],
        verify_with_llm: bool = True,
        top_k: int = 10
    ) -> Generator[Dict, None, List[NarrativeTrace]]:
        """
        Trace a single narrative across target collections.
        
        Args:
            narrative: The narrative to trace
            target_namespaces: List of {namespace, collection_id, collection_name}
            verify_with_llm: Whether to use LLM for match verification
            top_k: Number of top matches to return per collection
        
        Yields:
            Progress events
        
        Returns:
            List of NarrativeTrace objects
        """
        yield {
            "type": "start",
            "narrative_id": narrative.narrative_id,
            "narrative_text": narrative.text[:100]
        }
        
        traces = []
        
        for ns_info in target_namespaces:
            namespace = ns_info.get('namespace', '')
            collection_id = ns_info.get('collection_id', '')
            collection_name = ns_info.get('collection_name', '')
            
            yield {
                "type": "searching",
                "collection_id": collection_id,
                "collection_name": collection_name,
                "narrative_id": narrative.narrative_id
            }
            
            # Semantic search
            semantic_results = self._semantic_search(
                embedding=narrative.embedding,
                namespace=namespace,
                top_k=top_k * 2
            )
            
            # Keyword search using traceability hints
            keyword_results = self._keyword_search(
                keywords=narrative.traceability_hints + narrative.themes,
                namespace=namespace,
                top_k=top_k * 2
            )
            
            # Fuse results
            fused = self._fuse_results(semantic_results, keyword_results)
            
            yield {
                "type": "found_candidates",
                "collection_name": collection_name,
                "count": len(fused)
            }
            
            # Classify and verify top matches
            for result in fused[:top_k]:
                match_info = self._classify_match(
                    narrative=narrative,
                    result=result,
                    verify=verify_with_llm
                )
                
                if match_info['match_type'] != MatchType.NO_MATCH:
                    trace = NarrativeTrace(
                        trace_id=generate_trace_id(),
                        narrative_id=narrative.narrative_id,
                        target_doc_id=result.get('doc_id', ''),
                        target_doc_name=result.get('filename', result.get('doc_id', '')),
                        collection_id=collection_id,
                        collection_name=collection_name,
                        match_type=match_info['match_type'],
                        match_text=result.get('text', '')[:500],
                        similarity_score=match_info['score'],
                        context=result.get('context', '')[:300],
                        page_number=result.get('page', 0),
                        verification=match_info.get('reasoning', '')
                    )
                    traces.append(trace)
        
        yield {
            "type": "complete",
            "narrative_id": narrative.narrative_id,
            "traces": [t.to_dict() for t in traces],
            "trace_count": len(traces)
        }
        
        return traces
    
    def trace_all_narratives(
        self,
        narratives: List[Narrative],
        target_namespaces: List[Dict],
        verify_with_llm: bool = True,
        top_k_per_collection: int = 5
    ) -> Generator[Dict, None, Tuple[List[NarrativeTrace], Dict]]:
        """
        Trace all narratives across all target collections.
        
        Args:
            narratives: List of narratives to trace
            target_namespaces: List of target collection info
            verify_with_llm: Use LLM verification
            top_k_per_collection: Top matches per collection per narrative
        
        Yields:
            Progress events
        
        Returns:
            Tuple of (all_traces, trace_matrix)
        """
        total_ops = len(narratives) * len(target_namespaces)
        current = 0
        
        yield {
            "type": "start",
            "total_narratives": len(narratives),
            "total_collections": len(target_namespaces),
            "total_operations": total_ops
        }
        
        all_traces = []
        
        for i, narrative in enumerate(narratives):
            yield {
                "type": "narrative_start",
                "narrative_id": narrative.narrative_id,
                "narrative_num": i + 1,
                "total_narratives": len(narratives),
                "narrative_text": narrative.text[:80] + "..."
            }
            
            narrative_traces = []
            for event in self.trace_narrative(
                narrative=narrative,
                target_namespaces=target_namespaces,
                verify_with_llm=verify_with_llm,
                top_k=top_k_per_collection
            ):
                if event['type'] == 'complete':
                    narrative_traces = [
                        NarrativeTrace.from_dict(t) if isinstance(t, dict) else t
                        for t in event.get('traces', [])
                    ]
                    all_traces.extend(narrative_traces)
                else:
                    yield event
            
            current += len(target_namespaces)
            yield {
                "type": "narrative_complete",
                "narrative_id": narrative.narrative_id,
                "traces_found": len(narrative_traces),
                "progress": current / total_ops if total_ops > 0 else 1
            }
        
        # Build trace matrix
        trace_matrix = self._build_trace_matrix(
            narratives=narratives,
            collections=target_namespaces,
            traces=all_traces
        )
        
        yield {
            "type": "complete",
            "total_traces": len(all_traces),
            "traces": [t.to_dict() for t in all_traces],
            "trace_matrix": trace_matrix
        }
        
        return (all_traces, trace_matrix)
    
    def _semantic_search(
        self,
        embedding: List[float],
        namespace: str,
        top_k: int = 20
    ) -> List[Dict]:
        """Search using embedding similarity."""
        
        if not embedding or not self.index:
            return []
        
        try:
            results = self.index.query(
                vector=embedding,
                namespace=namespace,
                top_k=top_k,
                include_metadata=True
            )
            
            return [
                {
                    'doc_id': m.metadata.get('doc_id', m.id),
                    'filename': m.metadata.get('filename', ''),
                    'text': m.metadata.get('text', ''),
                    'context': m.metadata.get('context', ''),
                    'page': m.metadata.get('page', 0),
                    'score': m.score,
                    'source': 'semantic'
                }
                for m in results.matches
            ]
        except Exception as e:
            print(f"Semantic search error: {e}")
            return []
    
    def _keyword_search(
        self,
        keywords: List[str],
        namespace: str,
        top_k: int = 20
    ) -> List[Dict]:
        """Search using keyword-based query embedding."""
        
        if not keywords:
            return []
        
        # Generate embedding for keyword query
        query_text = " ".join(keywords[:20])  # Limit keywords
        embedding = self._get_embedding(query_text)
        
        if not embedding:
            return []
        
        try:
            results = self.index.query(
                vector=embedding,
                namespace=namespace,
                top_k=top_k,
                include_metadata=True
            )
            
            # Boost results containing exact keywords
            boosted_results = []
            for m in results.matches:
                text = m.metadata.get('text', '').lower()
                keyword_hits = sum(1 for kw in keywords if kw.lower() in text)
                boosted_score = m.score * (1 + 0.1 * min(keyword_hits, 5))
                
                boosted_results.append({
                    'doc_id': m.metadata.get('doc_id', m.id),
                    'filename': m.metadata.get('filename', ''),
                    'text': m.metadata.get('text', ''),
                    'context': m.metadata.get('context', ''),
                    'page': m.metadata.get('page', 0),
                    'score': boosted_score,
                    'keyword_hits': keyword_hits,
                    'source': 'keyword'
                })
            
            return boosted_results
            
        except Exception as e:
            print(f"Keyword search error: {e}")
            return []
    
    def _fuse_results(
        self,
        semantic_results: List[Dict],
        keyword_results: List[Dict]
    ) -> List[Dict]:
        """Reciprocal Rank Fusion of results."""
        
        k = 60  # RRF constant
        scores = {}
        data_store = {}
        
        # Score semantic results
        for rank, r in enumerate(semantic_results):
            key = f"{r['doc_id']}:{hash(r['text'][:100])}"
            scores[key] = scores.get(key, 0) + 1 / (k + rank + 1)
            if key not in data_store:
                data_store[key] = r
        
        # Score keyword results
        for rank, r in enumerate(keyword_results):
            key = f"{r['doc_id']}:{hash(r['text'][:100])}"
            scores[key] = scores.get(key, 0) + 1 / (k + rank + 1)
            if key not in data_store:
                data_store[key] = r
        
        # Sort by fused score
        fused = []
        for key, score in sorted(scores.items(), key=lambda x: -x[1]):
            if key in data_store:
                data = data_store[key].copy()
                data['fused_score'] = score
                fused.append(data)
        
        return fused
    
    def _classify_match(
        self,
        narrative: Narrative,
        result: Dict,
        verify: bool = True
    ) -> Dict:
        """Classify the type and quality of match."""
        
        score = result.get('fused_score', result.get('score', 0))
        
        if not verify:
            # Quick classification based on score only
            for match_type, threshold in self.MATCH_THRESHOLDS.items():
                if score >= threshold:
                    return {'match_type': match_type, 'score': score}
            return {'match_type': MatchType.NO_MATCH, 'score': score}
        
        # LLM verification
        prompt = f"""Analyze if this text passage contains or references the given narrative.

NARRATIVE (the message we're looking for):
{narrative.text}

PASSAGE (from target document):
{result.get('text', '')[:1500]}

TASK: Determine how well the passage matches the narrative.

Match Types:
1. EXACT - The passage states essentially the same message with similar wording
2. PARAPHRASE - The passage expresses the same core idea but in different words
3. THEME_REFERENCE - The passage discusses related themes but makes different specific claims
4. INDIRECT - The passage tangentially relates or provides background context
5. NO_MATCH - The passage is unrelated to the narrative

Consider:
- Does the passage support or echo the narrative's main point?
- Are similar claims, data, or conclusions present?
- Is the passage about the same topic/issue?

Return ONLY a JSON object (no markdown):
{{"match_type": "EXACT|PARAPHRASE|THEME_REFERENCE|INDIRECT|NO_MATCH", "confidence": 0.0-1.0, "reasoning": "brief explanation"}}"""

        try:
            response = self.bedrock.converse(
                modelId=self.NOVA_PRO_MODEL,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 300, "temperature": 0}
            )
            
            text = response['output']['message']['content'][0]['text'].strip()
            
            # Parse JSON
            if "```" in text:
                text = text.split("```")[1].split("```")[0]
                if text.startswith("json"):
                    text = text[4:]
            
            result_json = json.loads(text)
            match_type_str = result_json.get('match_type', 'NO_MATCH').lower()
            
            # Map to MatchType enum
            match_type_map = {
                'exact': MatchType.EXACT,
                'paraphrase': MatchType.PARAPHRASE,
                'theme_reference': MatchType.THEME_REFERENCE,
                'indirect': MatchType.INDIRECT,
                'no_match': MatchType.NO_MATCH
            }
            
            return {
                'match_type': match_type_map.get(match_type_str, MatchType.NO_MATCH),
                'score': result_json.get('confidence', score),
                'reasoning': result_json.get('reasoning', '')
            }
            
        except Exception as e:
            print(f"LLM verification error: {e}")
            # Fallback to score-based classification
            for match_type, threshold in self.MATCH_THRESHOLDS.items():
                if score >= threshold:
                    return {'match_type': match_type, 'score': score}
            return {'match_type': MatchType.NO_MATCH, 'score': score}
    
    def _build_trace_matrix(
        self,
        narratives: List[Narrative],
        collections: List[Dict],
        traces: List[NarrativeTrace]
    ) -> Dict:
        """Build a matrix showing which narratives appear in which collections."""
        
        matrix = {}
        
        for narrative in narratives:
            narrative_traces = [
                t for t in traces if t.narrative_id == narrative.narrative_id
            ]
            
            matrix[narrative.narrative_id] = {
                'narrative_text': narrative.text[:150] + ('...' if len(narrative.text) > 150 else ''),
                'themes': narrative.themes,
                'total_traces': len(narrative_traces),
                'collections': {}
            }
            
            for col in collections:
                col_id = col.get('collection_id', '')
                col_name = col.get('collection_name', col_id)
                
                col_traces = [
                    t for t in narrative_traces if t.collection_id == col_id
                ]
                
                if col_traces:
                    strongest = max(col_traces, key=lambda t: t.similarity_score)
                    match_types = list(set(t.match_type.value for t in col_traces))
                    
                    matrix[narrative.narrative_id]['collections'][col_id] = {
                        'collection_name': col_name,
                        'count': len(col_traces),
                        'strongest_score': strongest.similarity_score,
                        'strongest_match_type': strongest.match_type.value,
                        'match_types': match_types,
                        'documents': list(set(t.target_doc_name for t in col_traces))
                    }
                else:
                    matrix[narrative.narrative_id]['collections'][col_id] = {
                        'collection_name': col_name,
                        'count': 0,
                        'strongest_score': 0,
                        'strongest_match_type': None,
                        'match_types': [],
                        'documents': []
                    }
        
        return matrix
    
    def _get_embedding(self, text: str) -> List[float]:
        """Generate embedding for text."""
        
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


def run_trace(
    bedrock_runtime,
    pinecone_index,
    narratives: List[Narrative],
    target_namespaces: List[Dict],
    verify_with_llm: bool = True
) -> Generator[Dict, None, Tuple[List[NarrativeTrace], Dict]]:
    """
    Convenience function to run narrative tracing.
    
    Args:
        bedrock_runtime: Boto3 Bedrock runtime client
        pinecone_index: Pinecone index
        narratives: List of narratives to trace
        target_namespaces: List of target namespace info
        verify_with_llm: Use LLM verification
    
    Yields:
        Progress events
    
    Returns:
        Tuple of (traces, trace_matrix)
    """
    engine = TraceEngine(bedrock_runtime, pinecone_index)
    return engine.trace_all_narratives(
        narratives=narratives,
        target_namespaces=target_namespaces,
        verify_with_llm=verify_with_llm
    )

