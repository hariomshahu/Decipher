#!/usr/bin/env python3
"""
Hybrid Retrieval System for USAID RAG
Strategy:
1. Metadata Index Search → Top 20 document-level results
2. Dense + Sparse Search (with filters) → Top 20 chunk-level results each
3. Rerank both sets separately
4. Combine using Reciprocal Rank Fusion (RRF)
"""

import os
import json
import boto3
from pinecone import Pinecone
from typing import List, Dict, Optional, Tuple
from collections import defaultdict
from dotenv import load_dotenv
import time

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
S3_BUCKET = os.getenv('S3_BUCKET')

# Index names
METADATA_INDEX_NAME = os.getenv('METADATA_INDEX_NAME', 'usaid-metadata-prod')
DENSE_INDEX_NAME = os.getenv('DENSE_INDEX_NAME', 'usaid-dense-prod')
SPARSE_INDEX_NAME = os.getenv('SPARSE_INDEX_NAME', 'usaid-sparse-prod')

# Embedding dimension
EMBEDDING_DIMENSION = 1024

# Initialize clients
pc = Pinecone(api_key=PINECONE_API_KEY)
s3_client = boto3.client('s3', region_name=AWS_REGION)
bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)

# Initialize indexes
metadata_index = pc.Index(METADATA_INDEX_NAME)
dense_index = pc.Index(DENSE_INDEX_NAME)
sparse_index = pc.Index(SPARSE_INDEX_NAME)


class HybridRetriever:
    """
    Hybrid retrieval combining metadata, dense, and sparse search
    with reranking and reciprocal rank fusion
    """
    
    def __init__(self):
        self.metadata_index = metadata_index
        self.dense_index = dense_index
        self.sparse_index = sparse_index
        self.s3_client = s3_client
        self.bedrock_runtime = bedrock_runtime
    
    def get_embedding(self, text: str) -> List[float]:
        """Generate embedding using Titan v2"""
        try:
            body = json.dumps({
                "inputText": text[:8000],
                "dimensions": EMBEDDING_DIMENSION,
                "normalize": True
            })
            
            response = self.bedrock_runtime.invoke_model(
                modelId='amazon.titan-embed-text-v2:0',
                contentType='application/json',
                accept='application/json',
                body=body
            )
            
            response_body = json.loads(response['body'].read())
            return response_body['embedding']
        
        except Exception as e:
            print(f"Error generating embedding: {e}")
            return None
    
    def build_filter(self, filters: Dict) -> Dict:
        """
        Build Pinecone filter from query parameters
        
        Supported filters:
        - region: str (e.g., 'Sub-Saharan Africa')
        - country: str or list (e.g., 'Kenya' or ['Kenya', 'Tanzania'])
        - fiscal_year: str or list (e.g., 'FY2024' or ['FY2023', 'FY2024'])
        - sectors: list (e.g., ['Agriculture & Food Security'])
        - target_beneficiaries: list (e.g., ['Women', 'Youth'])
        - document_date: str or list (e.g., '2024' or ['2023', '2024'] or ['2024-03'])
          Format: YYYY, YYYY-MM, or YYYY-MM-DD
          Note: For year-only filters (YYYY), matches documents from that year (e.g., '2024' matches '2024', '2024-03', '2024-03-15')
        """
        if not filters:
            return {}
        
        filter_clauses = []
        
        # Region filter - support multiple values with $or
        if filters.get('region'):
            if isinstance(filters['region'], list) and len(filters['region']) > 0:
                # Multiple regions - use $or to match any of them
                if len(filters['region']) == 1:
                    filter_clauses.append({'region': {'$eq': filters['region'][0]}})
                else:
                    region_clauses = [{'region': {'$eq': region}} for region in filters['region']]
                    filter_clauses.append({'$or': region_clauses})
            elif filters['region']:
                # Single region value
                filter_clauses.append({'region': {'$eq': filters['region']}})
        
        # Array filters (use $in)
        # Country (array field)
        if filters.get('country'):
            if isinstance(filters['country'], list):
                # Match any of the specified countries
                filter_clauses.append({'country': {'$in': filters['country']}})
            else:
                # Single country - use $in to check if it's in the array
                filter_clauses.append({'country': {'$in': [filters['country']]}})
        
        # Fiscal year (array field)
        if filters.get('fiscal_year'):
            if isinstance(filters['fiscal_year'], list):
                # Match any of the specified fiscal years
                filter_clauses.append({'fiscal_year': {'$in': filters['fiscal_year']}})
            else:
                # Single fiscal year - use $in to check if it's in the array
                filter_clauses.append({'fiscal_year': {'$in': [filters['fiscal_year']]}})
        
        # Sectors (array field)
        if filters.get('sectors'):
            if isinstance(filters['sectors'], list):
                # Match any of the specified sectors
                filter_clauses.append({'sectors': {'$in': filters['sectors']}})
            else:
                filter_clauses.append({'sectors': {'$in': [filters['sectors']]}})

        
        # Beneficiaries (array field)
        if filters.get('target_beneficiaries'):
            if isinstance(filters['target_beneficiaries'], list):
                filter_clauses.append({'target_beneficiaries': {'$in': filters['target_beneficiaries']}})
            else:
                filter_clauses.append({'target_beneficiaries': {'$in': [filters['target_beneficiaries']]}})
        
        # Document date (string field, but support prefix matching for year-only filters)
        if filters.get('document_date'):
            document_dates = filters['document_date'] if isinstance(filters['document_date'], list) else [filters['document_date']]
            
            # Build date filter clauses
            date_clauses = []
            for date_filter in document_dates:
                # If it's a year-only filter (YYYY), use regex to match any date starting with that year
                # This allows "2024" to match "2024", "2024-03", "2024-03-15"
                if len(date_filter) == 4 and date_filter.isdigit():
                    # Year-only: match documents where document_date starts with YYYY
                    date_clauses.append({'document_date': {'$regex': f'^{date_filter}'}})
                else:
                    # Exact match for YYYY-MM or YYYY-MM-DD
                    date_clauses.append({'document_date': {'$eq': date_filter}})
            
            # Combine date clauses with $or
            if len(date_clauses) == 1:
                filter_clauses.append(date_clauses[0])
            elif len(date_clauses) > 1:
                filter_clauses.append({'$or': date_clauses})
        
        # Combine with $and if multiple filters
        if len(filter_clauses) == 0:
            return {}
        elif len(filter_clauses) == 1:
            return filter_clauses[0]
        else:
            return {'$and': filter_clauses}
    
    def search_metadata_index(self, query: str, filters: Dict = None, 
                              top_k: int = 20) -> List[Dict]:
        """
        Search metadata index (document-level)
        Returns top K document-level results
        """
        # Generate query embedding
        query_embedding = self.get_embedding(query)
        if not query_embedding:
            return []
        
        # Build filter
        pinecone_filter = self.build_filter(filters) if filters else None
        
        # Search
        try:
            results = self.metadata_index.query(
                vector=query_embedding,
                filter=pinecone_filter,
                top_k=top_k,
                include_metadata=True
            )
            
            return [
                {
                    'id': match['id'],
                    'score': match['score'],
                    'metadata': match['metadata'],
                    'source': 'metadata_index'
                }
                for match in results['matches']
            ]
        
        except Exception as e:
            print(f"Error searching metadata index: {e}")
            return []
    
    def search_dense_index(self, query: str, filters: Dict = None, 
                           top_k: int = 20) -> List[Dict]:
        """
        Search dense index (chunk-level semantic)
        Returns top K chunk-level results
        """
        # Generate query embedding
        query_embedding = self.get_embedding(query)
        if not query_embedding:
            return []
        
        # Build filter
        pinecone_filter = self.build_filter(filters) if filters else None
        
        # Search
        try:
            results = self.dense_index.query(
                vector=query_embedding,
                filter=pinecone_filter,
                top_k=top_k,
                namespace="__default__",
                include_metadata=True
            )
            
            return [
                {
                    'id': match['id'],
                    'score': match['score'],
                    'metadata': match['metadata'],
                    'source': 'dense_index'
                }
                for match in results['matches']
            ]
        
        except Exception as e:
            print(f"Error searching dense index: {e}")
            return []
    
    def search_sparse_index(self, query: str, filters: Dict = None, 
                            top_k: int = 20) -> List[Dict]:
        """
        Search sparse index (chunk-level keyword-focused)
        Returns top K chunk-level results
        Note: Now uses dense vectors (Titan embeddings) like dense index
        """
        # Generate query embedding (same as dense)
        query_embedding = self.get_embedding(query)
        if not query_embedding:
            return []
        
        # Build filter
        pinecone_filter = self.build_filter(filters) if filters else None
        
        # Search using standard query (not inference API)
        try:
            results = self.sparse_index.query(
                vector=query_embedding,
                filter=pinecone_filter,
                top_k=top_k,
                namespace="__default__",
                include_metadata=True
            )
            
            return [
                {
                    'id': match['id'],
                    'score': match['score'],
                    'metadata': match['metadata'],
                    'source': 'sparse_index'
                }
                for match in results['matches']
            ]
        
        except Exception as e:
            print(f"Error searching sparse index: {e}")
            return []
    
    def rerank_results(self, results: List[Dict]) -> List[Dict]:
        """
        Simple reranking: normalize scores and sort
        In production, use a reranker model like Cohere or Cross-Encoder
        """
        if not results:
            return []
        
        # Normalize scores to 0-1 range
        if len(results) > 0:
            max_score = max(r['score'] for r in results)
            min_score = min(r['score'] for r in results)
            score_range = max_score - min_score if max_score != min_score else 1.0
            
            for r in results:
                r['normalized_score'] = (r['score'] - min_score) / score_range if score_range > 0 else 1.0
        
        # Sort by normalized score
        return sorted(results, key=lambda x: x.get('normalized_score', 0), reverse=True)
    
    def reciprocal_rank_fusion(self, 
                                metadata_results: List[Dict], 
                                chunk_results: List[Dict],
                                k: int = 60) -> List[Dict]:
        """
        Combine results using Reciprocal Rank Fusion (RRF)
        
        RRF score = Σ 1/(k + rank_i)
        
        Args:
            metadata_results: Reranked document-level results
            chunk_results: Reranked chunk-level results (dense + sparse combined)
            k: RRF constant (default: 60)
        
        Returns:
            Fused results sorted by RRF score
        """
        scores = defaultdict(lambda: {'score': 0.0, 'data': None})
        
        # Add metadata results (higher weight for document-level)
        for rank, result in enumerate(metadata_results, 1):
            result_id = result['id']
            # Give document-level results 2x weight
            scores[result_id]['score'] += 2.0 / (k + rank)
            scores[result_id]['data'] = result
        
        # Add chunk results
        for rank, result in enumerate(chunk_results, 1):
            result_id = result['id']
            scores[result_id]['score'] += 1.0 / (k + rank)
            if scores[result_id]['data'] is None:
                scores[result_id]['data'] = result
        
        # Sort by RRF score
        fused = sorted(
            scores.values(),
            key=lambda x: x['score'],
            reverse=True
        )
        
        # Add RRF score to results
        results = []
        for item in fused:
            result = item['data']
            result['rrf_score'] = item['score']
            results.append(result)
        
        return results
    
    def retrieve(self, 
                 query: str, 
                 filters: Dict = None,
                 top_k: int = 10,
                 metadata_k: int = 20,
                 chunk_k: int = 20) -> Dict:
        """
        Main hybrid retrieval method
        
        Args:
            query: Search query
            filters: Metadata filters (region, country, sectors, etc.)
            top_k: Final number of results to return
            metadata_k: Number of document-level results to fetch
            chunk_k: Number of chunk-level results to fetch per index
        
        Returns:
            Dict with fused results and debug info
        """
        start_time = time.time()
        
        print(f"\n🔍 Query: {query}")
        if filters:
            print(f"📋 Filters: {filters}")
        
        # Step 1: Search metadata index (document-level)
        print("\n1️⃣ Searching metadata index (document-level)...")
        metadata_results = self.search_metadata_index(query, filters, top_k=metadata_k)
        print(f"   Found {len(metadata_results)} document-level results")
        
        # Step 2: Search dense index (chunk-level semantic)
        print("\n2️⃣ Searching dense index (chunk-level semantic)...")
        dense_results = self.search_dense_index(query, filters, top_k=chunk_k)
        print(f"   Found {len(dense_results)} semantic chunk results")
        
        # Step 3: Search sparse index (chunk-level keyword)
        print("\n3️⃣ Searching sparse index (chunk-level BM25)...")
        sparse_results = self.search_sparse_index(query, filters, top_k=chunk_k)
        print(f"   Found {len(sparse_results)} keyword chunk results")
        
        # Step 4: Rerank document-level results
        print("\n4️⃣ Reranking document-level results...")
        reranked_metadata = self.rerank_results(metadata_results)
        
        # Step 5: Combine and rerank chunk-level results
        print("\n5️⃣ Combining and reranking chunk-level results...")
        combined_chunks = dense_results + sparse_results
        reranked_chunks = self.rerank_results(combined_chunks)
        
        # Step 6: Fusion using RRF
        print("\n6️⃣ Fusing results with Reciprocal Rank Fusion...")
        fused_results = self.reciprocal_rank_fusion(
            reranked_metadata,
            reranked_chunks
        )
        
        # Get top K
        final_results = fused_results[:top_k]
        
        elapsed = time.time() - start_time
        
        print(f"\n✓ Retrieved {len(final_results)} results in {elapsed:.2f}s")
        
        return {
            'query': query,
            'filters': filters,
            'results': final_results,
            'debug': {
                'metadata_results': len(metadata_results),
                'dense_results': len(dense_results),
                'sparse_results': len(sparse_results),
                'fused_results': len(fused_results),
                'elapsed_time': elapsed
            }
        }
    
    def format_results(self, retrieval_output: Dict) -> str:
        """Format retrieval results for display"""
        results = retrieval_output['results']
        
        output = []
        output.append("\n" + "="*80)
        output.append("RETRIEVAL RESULTS")
        output.append("="*80)
        output.append(f"\nQuery: {retrieval_output['query']}")
        if retrieval_output.get('filters'):
            output.append(f"Filters: {retrieval_output['filters']}")
        output.append(f"\nTop {len(results)} Results:\n")
        
        for i, result in enumerate(results, 1):
            output.append(f"\n{i}. Score: {result.get('rrf_score', 0):.4f} | Source: {result.get('source', 'unknown')}")
            
            metadata = result.get('metadata', {})
            output.append(f"   Title: {metadata.get('title', 'N/A')}")
            output.append(f"   Country: {metadata.get('country', 'N/A')}")
            output.append(f"   Region: {metadata.get('region', 'N/A')}")
            
            if metadata.get('sectors'):
                output.append(f"   Sectors: {', '.join(metadata['sectors'][:3])}")
            
            if metadata.get('chunk_text'):
                chunk_preview = metadata['chunk_text'][:200] + "..."
                output.append(f"   Preview: {chunk_preview}")
            elif metadata.get('summary'):
                summary_preview = metadata['summary'][:200] + "..."
                output.append(f"   Summary: {summary_preview}")
        
        output.append("\n" + "="*80)
        output.append("DEBUG INFO")
        output.append("="*80)
        debug = retrieval_output.get('debug', {})
        output.append(f"Metadata results: {debug.get('metadata_results', 0)}")
        output.append(f"Dense results: {debug.get('dense_results', 0)}")
        output.append(f"Sparse results: {debug.get('sparse_results', 0)}")
        output.append(f"Fused results: {debug.get('fused_results', 0)}")
        output.append(f"Elapsed time: {debug.get('elapsed_time', 0):.2f}s")
        output.append("="*80)
        
        return "\n".join(output)


def main():
    """Example usage"""
    retriever = HybridRetriever()
    
    print("="*80)
    print("=== USAID Hybrid Retrieval System ===")
    print("="*80)
    print("\n🎯 Strategy:")
    print("   1. Metadata Index (document-level)")
    print("   2. Dense + Sparse Index (chunk-level)")
    print("   3. Rerank both separately")
    print("   4. Reciprocal Rank Fusion")
    
    # Example 1: Simple query
    print("\n\n" + "="*80)
    print("EXAMPLE 1: Simple Query")
    print("="*80)
    
    results = retriever.retrieve(
        query="Development Project that have help Singapore",
        top_k=5
    )
    print(retriever.format_results(results))
    
    # Example 2: Query with filters
    print("\n\n" + "="*80)
    print("EXAMPLE 2: Query with Filters")
    print("="*80)
    
    results = retriever.retrieve(
        query="Development Project that have help Tanzania",
        filters={
            'country': ['Tanzania'],
            # 'region': 'Latin America & Caribbean',
            
            
            'sectors': ['Education']
        },
        top_k=5
    )
    print(retriever.format_results(results))
    
    # Example 3: Multi-filter query
    print("\n\n" + "="*80)
    print("EXAMPLE 3: Complex Filters")
    print("="*80)
    
    results = retriever.retrieve(
        query="Development Project that have help Nicaraguans",
        filters={
            'country': 'Nicaragua',
            'fiscal_year': "FY1996",
            'target_beneficiaries': ["Local Government"]
        },
        top_k=5
    )
    print(retriever.format_results(results))
    
    print("\n\n✅ Examples complete!")


if __name__ == "__main__":
    main()

