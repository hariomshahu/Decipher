"""
FAR Hybrid Retrieval System

Combines three retrieval methods:
1. Direct Lookup - For specific section queries (e.g., "2.201")
2. Keyword Search - For FAR terminology (e.g., "entertainment costs")
3. RAG (Semantic Search) - For natural language queries

Uses Contextual Retrieval for better RAG accuracy.
"""

import os
import re
import json
import boto3
from typing import Dict, List, Optional, Tuple
from pinecone import Pinecone
from .storage import FARS3Storage
from .models import FARSection, FAR_PART_TITLES


class QueryRouter:
    """Classify queries and route to appropriate retrieval method"""
    
    # FAR section patterns
    SECTION_PATTERN = re.compile(r'\b(\d{1,2})\.(\d{1,3})(?:-(\d+))?\b')
    PART_PATTERN = re.compile(r'\b(?:far\s+)?part\s+(\d{1,2})\b', re.IGNORECASE)
    SUBPART_PATTERN = re.compile(r'\bsubpart\s+(\d{1,2}\.\d)\b', re.IGNORECASE)
    
    # FAR-specific keywords that indicate keyword search
    FAR_KEYWORDS = {
        'allowable', 'unallowable', 'cost', 'costs', 'clause', 'provision',
        'entertainment', 'lobbying', 'alcohol', 'advertising', 'travel',
        'compensation', 'bonus', 'pension', 'insurance', 'depreciation',
        'interest', 'patent', 'royalty', 'rental', 'lease', 'taxes',
        'small business', 'subcontracting', 'competition', 'sole source',
        'termination', 'modification', 'protest', 'claim', 'dispute',
        'audit', 'dcaa', 'dcma', 'cpsr', 'cas', 'certified',
        'commercial item', 'simplified acquisition', 'sealed bid',
        'negotiation', 'evaluation', 'award', 'proposal'
    }
    
    @classmethod
    def classify(cls, query: str) -> Tuple[str, Dict]:
        """
        Classify query and extract relevant parameters.
        
        Returns:
            (method, params)
            method: 'direct', 'keyword', 'rag', or 'hybrid'
            params: extracted info (section_number, part, keywords, etc.)
        """
        query_lower = query.lower().strip()
        params = {
            'original_query': query,
            'section_numbers': [],
            'part_numbers': [],
            'keywords': [],
            'is_question': '?' in query or query_lower.startswith(('what', 'how', 'can', 'is', 'are', 'when', 'why', 'which'))
        }
        
        # 1. Check for specific section numbers
        section_matches = cls.SECTION_PATTERN.findall(query)
        for match in section_matches:
            part, subpart, subsection = match
            if subsection:
                section_num = f"{part}.{subpart}-{subsection}"
            else:
                section_num = f"{part}.{subpart}"
            params['section_numbers'].append(section_num)
        
        # 2. Check for part numbers
        part_matches = cls.PART_PATTERN.findall(query)
        for match in part_matches:
            params['part_numbers'].append(int(match))
        
        # 3. Check for FAR keywords
        for keyword in cls.FAR_KEYWORDS:
            if keyword in query_lower:
                params['keywords'].append(keyword)
        
        # Determine routing method
        if params['section_numbers']:
            # Specific section requested - use direct lookup
            return 'direct', params
        
        elif params['part_numbers']:
            # Part number detected - use direct part lookup (even for questions)
            return 'direct_part', params
        
        elif params['keywords'] and len(params['keywords']) >= 2:
            # Multiple FAR keywords - use keyword search + RAG
            return 'hybrid', params
        
        elif params['keywords']:
            # Some keywords found - use keyword search
            return 'keyword', params
        
        else:
            # General question - use RAG
            return 'rag', params


class FARHybridRetrieval:
    """
    Hybrid retrieval system for FAR compliance.
    
    Combines:
    1. Direct S3 lookup for specific sections
    2. Keyword index for FAR terminology
    3. RAG with contextual embeddings for semantic search
    """
    
    def __init__(self, 
                 s3_bucket: str,
                 s3_prefix: str = "far_v2/",
                 pinecone_index_name: str = "far-hybrid-index"):
        
        # S3 storage
        self.storage = FARS3Storage(s3_bucket, s3_prefix)
        self.storage.load_indexes()
        
        # Pinecone for RAG
        pinecone_api_key = os.getenv('PINECONE_API_KEY')
        if pinecone_api_key:
            self.pc = Pinecone(api_key=pinecone_api_key)
            try:
                self.index = self.pc.Index(pinecone_index_name)
                print(f"✅ Connected to Pinecone index: {pinecone_index_name}")
            except:
                self.index = None
                print(f"⚠️ Pinecone index '{pinecone_index_name}' not found")
        else:
            self.pc = None
            self.index = None
        
        # Bedrock for embeddings and LLM
        self.bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
        
        # Query router
        self.router = QueryRouter()
    
    def generate_embedding(self, text: str) -> List[float]:
        """Generate embedding using AWS Titan"""
        try:
            response = self.bedrock.invoke_model(
                modelId='amazon.titan-embed-text-v2:0',
                body=json.dumps({"inputText": text[:8000]}),
                contentType='application/json',
                accept='application/json'
            )
            result = json.loads(response['body'].read())
            return result['embedding']
        except Exception as e:
            print(f"Embedding error: {e}")
            return []
    
    def direct_lookup(self, section_numbers: List[str]) -> List[Dict]:
        """Direct lookup of specific sections from S3"""
        
        results = []
        
        for section_num in section_numbers:
            section = self.storage.get_section(section_num)
            if section:
                results.append({
                    'section': section,
                    'method': 'direct',
                    'score': 1.0,  # Perfect match
                    'source_link': section.official_url
                })
                
                # Also get cross-referenced sections
                refs = self.storage.get_references(section_num)
                for ref in refs.get('outgoing', [])[:3]:
                    ref_section = self.storage.get_section(ref['id'])
                    if ref_section:
                        results.append({
                            'section': ref_section,
                            'method': 'reference',
                            'score': 0.9,
                            'source_link': ref_section.official_url,
                            'reference_context': ref['context']
                        })
        
        return results
    
    def keyword_search(self, keywords: List[str], limit: int = 10) -> List[Dict]:
        """Search by FAR keywords"""
        
        section_ids = self.storage.search_keywords(keywords, limit=limit)
        
        results = []
        for section_id in section_ids:
            section = self.storage.get_section(section_id)
            if section:
                # Score based on keyword match count
                match_count = sum(1 for kw in keywords if kw.lower() in section.full_text.lower())
                score = min(1.0, match_count / len(keywords))
                
                results.append({
                    'section': section,
                    'method': 'keyword',
                    'score': score,
                    'source_link': section.official_url,
                    'matched_keywords': [kw for kw in keywords if kw.lower() in section.full_text.lower()]
                })
        
        return results
    
    def rag_search(self, query: str, top_k: int = 10, part_filter: int = None) -> List[Dict]:
        """Semantic search using RAG with contextual embeddings"""
        
        if not self.index:
            print("⚠️ RAG not available (no Pinecone index)")
            return []
        
        # Generate query embedding
        embedding = self.generate_embedding(query)
        if not embedding:
            return []
        
        # Build filter
        filter_dict = None
        if part_filter:
            filter_dict = {"part": part_filter}
        
        # Search Pinecone
        response = self.index.query(
            vector=embedding,
            top_k=top_k,
            include_metadata=True,
            filter=filter_dict
        )
        
        results = []
        for match in response.matches:
            section_num = match.metadata.get('section_number', '')
            section = self.storage.get_section(section_num)
            
            if section:
                results.append({
                    'section': section,
                    'method': 'rag',
                    'score': match.score,
                    'source_link': section.official_url
                })
            else:
                # Fallback if section not in S3
                results.append({
                    'section_number': section_num,
                    'text': match.metadata.get('text', ''),
                    'method': 'rag',
                    'score': match.score,
                    'source_link': f"https://www.acquisition.gov/far/{section_num}"
                })
        
        return results
    
    def retrieve(self, query: str, top_k: int = 10) -> Dict:
        """
        Main retrieval method - routes to appropriate strategy.
        
        Returns:
            {
                'method': str,
                'results': List[Dict],
                'params': Dict,
                'source_links': List[str]
            }
        """
        
        # Classify query
        method, params = self.router.classify(query)
        
        print(f"\n🔍 Query: '{query}'")
        print(f"   Method: {method}")
        print(f"   Params: {params}")
        
        results = []
        
        if method == 'direct':
            # Direct section lookup
            results = self.direct_lookup(params['section_numbers'])
            
        elif method == 'direct_part':
            # Get part summary
            for part_num in params['part_numbers']:
                try:
                    response = self.storage.s3.get_object(
                        Bucket=self.storage.bucket,
                        Key=f"{self.storage.prefix}parts/part_{part_num}/_metadata.json"
                    )
                    part_data = json.loads(response['Body'].read())
                    results.append({
                        'part_summary': part_data,
                        'method': 'direct_part',
                        'score': 1.0,
                        'source_link': f"https://www.acquisition.gov/far/part-{part_num}"
                    })
                except:
                    pass
            
        elif method == 'keyword':
            # Keyword search
            results = self.keyword_search(params['keywords'], limit=top_k)
            
        elif method == 'hybrid':
            # Combined keyword + RAG
            keyword_results = self.keyword_search(params['keywords'], limit=top_k // 2)
            rag_results = self.rag_search(query, top_k=top_k // 2, 
                                          part_filter=params['part_numbers'][0] if params['part_numbers'] else None)
            
            # Merge and deduplicate
            seen = set()
            for r in keyword_results + rag_results:
                section_num = r.get('section', {}).section_number if r.get('section') else r.get('section_number')
                if section_num and section_num not in seen:
                    results.append(r)
                    seen.add(section_num)
            
        else:  # 'rag'
            # Pure semantic search
            results = self.rag_search(query, top_k=top_k,
                                     part_filter=params['part_numbers'][0] if params['part_numbers'] else None)
        
        # Sort by score
        results.sort(key=lambda x: x.get('score', 0), reverse=True)
        
        # Extract source links
        source_links = []
        for r in results:
            if 'source_link' in r:
                source_links.append(r['source_link'])
        
        return {
            'method': method,
            'results': results[:top_k],
            'params': params,
            'source_links': list(dict.fromkeys(source_links))  # Unique, ordered
        }
    
    def expand_references(self, results: List[Dict], max_refs: int = 3) -> List[Dict]:
        """Expand results with cross-referenced sections"""
        
        expanded = results.copy()
        seen = set(r.get('section', {}).section_number if r.get('section') else '' for r in results)
        
        for result in results[:5]:  # Only expand top 5
            section = result.get('section')
            if not section:
                continue
            
            refs = self.storage.get_references(section.section_number)
            
            for ref in refs.get('outgoing', [])[:max_refs]:
                if ref['id'] not in seen:
                    ref_section = self.storage.get_section(ref['id'])
                    if ref_section:
                        expanded.append({
                            'section': ref_section,
                            'method': 'expanded_ref',
                            'score': result.get('score', 0.5) * 0.8,
                            'source_link': ref_section.official_url,
                            'reference_context': ref['context']
                        })
                        seen.add(ref['id'])
        
        return expanded




