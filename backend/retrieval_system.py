#!/usr/bin/env python3
"""
Retrieval System - Core RAG Retrieval Engine

Provides multiple retrieval methods for document search:
1. Dense + Sparse (semantic + keyword search)
2. Dense + Sparse with filters
3. Metadata Index (document-level search)
4. Metadata Index with filters
5. Hybrid (Metadata + Dense + Sparse + RRF fusion) - Primary method

Used by Chat API and MEL Agent for RAG-powered responses.
"""

import os
import json
import time
from typing import Dict, List, Optional
from dotenv import load_dotenv
from filter_extractor import FilterExtractor
from hybrid_retriever import HybridRetriever
from deduplication import deduplicate_and_diversify
from document_diversity import diversify_by_document

load_dotenv()


class RetrievalComparison:
    """Compare different retrieval methods"""

    def __init__(self):
        self.retriever = HybridRetriever()
        self.filter_extractor = FilterExtractor()

    def method1_dense_sparse_no_filters(self, query: str, top_k: int = 10, enable_dedup: bool = True) -> Dict:
        """
        Method 1: Dense + Sparse indexes without filters
        Simple semantic + keyword search combined
        """
        start_time = time.time()

        # Search dense index
        dense_results = self.retriever.search_dense_index(
            query=query,
            filters=None,
            top_k=top_k * 2
        )

        # Search sparse index
        sparse_results = self.retriever.search_sparse_index(
            query=query,
            filters=None,
            top_k=top_k * 2
        )

        # Combine results
        combined = dense_results + sparse_results

        # Deduplicate and diversify if enabled
        if enable_dedup:
            final_results = deduplicate_and_diversify(
                combined,
                top_k=top_k,
                exact_dedup=True,
                apply_mmr=True,
                mmr_lambda=0.7
            )
        else:
            reranked = self.retriever.rerank_results(combined)
            final_results = reranked[:top_k]

        elapsed = time.time() - start_time

        return {
            'method': 'Dense + Sparse (No Filters)',
            'description': 'Semantic + keyword search without metadata filtering' + (' + dedup/MMR' if enable_dedup else ''),
            'query': query,
            'filters': None,
            'results': final_results,
            'metrics': {
                'num_results': len(final_results),
                'dense_count': len(dense_results),
                'sparse_count': len(sparse_results),
                'deduplication_enabled': enable_dedup,
                'elapsed_time': elapsed
            }
        }

    def method2_dense_sparse_with_filters(self, query: str, filters: Dict, top_k: int = 10, enable_dedup: bool = True) -> Dict:
        """
        Method 2: Dense + Sparse indexes with metadata filters
        Filtered semantic + keyword search
        """
        start_time = time.time()

        # Search dense index with filters
        dense_results = self.retriever.search_dense_index(
            query=query,
            filters=filters,
            top_k=top_k * 2
        )

        # Search sparse index with filters
        sparse_results = self.retriever.search_sparse_index(
            query=query,
            filters=filters,
            top_k=top_k * 2
        )

        # Combine results
        combined = dense_results + sparse_results

        # Deduplicate and diversify if enabled
        if enable_dedup:
            # First: deduplicate exact chunk duplicates + MMR
            deduplicated = deduplicate_and_diversify(
                combined,
                top_k=top_k * 3,  # Get more results for document diversity
                exact_dedup=True,
                apply_mmr=True,
                mmr_lambda=0.7
            )
            # Second: ensure document diversity (max 2 chunks per doc)
            final_results = diversify_by_document(
                deduplicated,
                top_k=top_k,
                max_chunks_per_doc=2
            )
        else:
            reranked = self.retriever.rerank_results(combined)
            final_results = reranked[:top_k]

        elapsed = time.time() - start_time

        return {
            'method': 'Dense + Sparse (With Filters)',
            'description': 'Semantic + keyword search with metadata filtering' + (' + dedup/diversity' if enable_dedup else ''),
            'query': query,
            'filters': filters,
            'results': final_results,
            'metrics': {
                'num_results': len(final_results),
                'dense_count': len(dense_results),
                'sparse_count': len(sparse_results),
                'deduplication_enabled': enable_dedup,
                'elapsed_time': elapsed
            }
        }

    def method3_metadata_only(self, query: str, filters: Optional[Dict] = None, top_k: int = 10) -> Dict:
        """
        Method 3: Metadata index only (document-level search)
        Search document summaries and metadata
        """
        start_time = time.time()

        # Search metadata index
        metadata_results = self.retriever.search_metadata_index(
            query=query,
            filters=filters,
            top_k=top_k
        )

        elapsed = time.time() - start_time

        return {
            'method': 'Metadata Index Only',
            'description': 'Document-level search on summaries and metadata',
            'query': query,
            'filters': filters,
            'results': metadata_results,
            'metrics': {
                'num_results': len(metadata_results),
                'elapsed_time': elapsed
            }
        }

    def method4_metadata_with_filters(self, query: str, filters: Optional[Dict] = None, top_k: int = 10) -> Dict:
        """
        Method 4: Metadata index with filters (document-level + filters)
        Document-level search with metadata filtering
        """
        start_time = time.time()

        # Search metadata index with filters
        metadata_results = self.retriever.search_metadata_index(
            query=query,
            filters=filters,
            top_k=top_k
        )

        elapsed = time.time() - start_time

        return {
            'method': 'Metadata Index (With Filters)',
            'description': 'Document-level search with metadata filtering (includes unknown)',
            'query': query,
            'filters': filters,
            'results': metadata_results,
            'metrics': {
                'num_results': len(metadata_results),
                'elapsed_time': elapsed
            }
        }

    def method5_hybrid_current(self, query: str, filters: Optional[Dict] = None, top_k: int = 10) -> Dict:
        """
        Method 5: Hybrid retrieval (current method)
        Metadata + Dense + Sparse with RRF fusion
        """
        start_time = time.time()

        # Use the full hybrid retrieval pipeline
        result = self.retriever.retrieve(
            query=query,
            filters=filters,
            top_k=top_k,
            metadata_k=20,
            chunk_k=20
        )

        elapsed = time.time() - start_time

        return {
            'method': 'Hybrid (Current Method)',
            'description': 'Metadata + Dense + Sparse with RRF fusion and reranking',
            'query': query,
            'filters': filters,
            'results': result['results'],
            'metrics': {
                'num_results': len(result['results']),
                'metadata_count': result['debug']['metadata_results'],
                'dense_count': result['debug']['dense_results'],
                'sparse_count': result['debug']['sparse_results'],
                'elapsed_time': elapsed
            }
        }

    def compare_all_methods(self, query: str, auto_extract_filters: bool = True,
                           manual_filters: Optional[Dict] = None, top_k: int = 10) -> Dict:
        """
        Compare all 5 retrieval methods side-by-side

        Args:
            query: Search query
            auto_extract_filters: Whether to auto-extract filters from query
            manual_filters: Optional manual filters to use instead
            top_k: Number of results per method

        Returns:
            Dict with results from all 5 methods
        """
        print(f"\n{'='*80}")
        print(f"RETRIEVAL METHODS COMPARISON")
        print(f"{'='*80}")
        print(f"Query: {query}")
        print(f"Top-K: {top_k}")
        print(f"{'='*80}\n")

        # Extract filters from query if requested
        extracted_filters = {}
        if auto_extract_filters:
            print("🔍 Extracting filters from query...")
            extracted_filters = self.filter_extractor.extract_filters_from_query(query)
            print(f"✓ Extracted filters: {json.dumps(extracted_filters, indent=2)}\n")

        # Use manual filters if provided, otherwise use extracted
        filters = manual_filters if manual_filters else extracted_filters

        # Run all 5 methods
        results = {
            'query': query,
            'extracted_filters': extracted_filters,
            'applied_filters': filters,
            'top_k': top_k,
            'methods': {}
        }

        # Method 1: Dense + Sparse (no filters)
        print("📊 Running Method 1: Dense + Sparse (No Filters)...")
        results['methods']['method1'] = self.method1_dense_sparse_no_filters(query, top_k)
        print(f"   ✓ Found {results['methods']['method1']['metrics']['num_results']} results "
              f"in {results['methods']['method1']['metrics']['elapsed_time']:.2f}s\n")

        # Method 2: Dense + Sparse (with filters)
        print("📊 Running Method 2: Dense + Sparse (With Filters + Unknown)...")
        results['methods']['method2'] = self.method2_dense_sparse_with_filters(query, filters, top_k)
        print(f"   ✓ Found {results['methods']['method2']['metrics']['num_results']} results "
              f"in {results['methods']['method2']['metrics']['elapsed_time']:.2f}s\n")

        # Method 3: Metadata only (no filters)
        print("📊 Running Method 3: Metadata Index Only (No Filters)...")
        results['methods']['method3'] = self.method3_metadata_only(query, None, top_k)
        print(f"   ✓ Found {results['methods']['method3']['metrics']['num_results']} results "
              f"in {results['methods']['method3']['metrics']['elapsed_time']:.2f}s\n")

        # Method 4: Metadata with filters
        print("📊 Running Method 4: Metadata Index (With Filters + Unknown)...")
        results['methods']['method4'] = self.method4_metadata_with_filters(query, filters, top_k)
        print(f"   ✓ Found {results['methods']['method4']['metrics']['num_results']} results "
              f"in {results['methods']['method4']['metrics']['elapsed_time']:.2f}s\n")

        # Method 5: Hybrid (current)
        print("📊 Running Method 5: Hybrid (Current Method)...")
        results['methods']['method5'] = self.method5_hybrid_current(query, filters, top_k)
        print(f"   ✓ Found {results['methods']['method5']['metrics']['num_results']} results "
              f"in {results['methods']['method5']['metrics']['elapsed_time']:.2f}s\n")

        print(f"{'='*80}")
        print(f"✅ Comparison complete!")
        print(f"{'='*80}\n")

        return results

    def format_comparison_summary(self, comparison_results: Dict) -> str:
        """Format comparison results for terminal display"""
        output = []
        output.append("\n" + "="*100)
        output.append("RETRIEVAL COMPARISON SUMMARY")
        output.append("="*100)
        output.append(f"\nQuery: {comparison_results['query']}")
        output.append(f"Extracted Filters: {json.dumps(comparison_results['extracted_filters'], indent=2)}")
        output.append(f"Applied Filters: {json.dumps(comparison_results['applied_filters'], indent=2)}")
        output.append(f"Top-K: {comparison_results['top_k']}")
        output.append("\n" + "-"*100)

        for method_key, method_data in comparison_results['methods'].items():
            output.append(f"\n{method_data['method']}")
            output.append(f"Description: {method_data['description']}")
            output.append(f"Metrics: {json.dumps(method_data['metrics'], indent=2)}")
            output.append(f"\nTop 3 Results:")

            for i, result in enumerate(method_data['results'][:3], 1):
                score = result.get('rrf_score') or result.get('normalized_score') or result.get('score', 0)
                metadata = result.get('metadata', {})
                title = metadata.get('title', 'N/A')[:80]
                output.append(f"  {i}. Score: {score:.4f} | {title}")

            output.append("-"*100)

        output.append("\n" + "="*100)
        return "\n".join(output)


def main():
    """Test comparison with example queries"""
    comparison = RetrievalComparison()

    test_queries = [
        "Agriculture projects in Kenya that helped farmers",
        "Education programs for women in Tanzania",
        "Health projects in Latin America",
    ]

    for query in test_queries:
        # Run comparison
        results = comparison.compare_all_methods(
            query=query,
            auto_extract_filters=True,
            top_k=5
        )

        # Print summary
        print(comparison.format_comparison_summary(results))

        # Save results to file
        output_file = f"comparison_results_{int(time.time())}.json"
        with open(output_file, 'w') as f:
            json.dump(results, f, indent=2)
        print(f"\n💾 Full results saved to: {output_file}\n\n")


if __name__ == "__main__":
    main()
