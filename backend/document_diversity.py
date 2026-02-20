#!/usr/bin/env python3
"""
Document-level diversity for RAG results

Ensures results come from diverse documents, not multiple chunks from same doc
"""

from typing import List, Dict
from collections import defaultdict


def diversify_by_document(results: List[Dict],
                          top_k: int = 10,
                          max_chunks_per_doc: int = 2,
                          doc_key: str = 's3_key') -> List[Dict]:
    """
    Ensure diversity across documents

    Problem: Search might return 5 chunks from same document
    Solution: Limit chunks per document, prioritize document diversity

    Args:
        results: List of chunk-level results
        top_k: Total number of results to return
        max_chunks_per_doc: Maximum chunks from same document (1-3 recommended)
        doc_key: Metadata key identifying the document ('s3_key', 'title', etc.)

    Returns:
        Diversified results with max N chunks per document
    """
    if not results:
        return []

    # Track chunks per document
    doc_chunks = defaultdict(list)

    # Group results by document
    for result in results:
        metadata = result.get('metadata', {})
        doc_id = metadata.get(doc_key, result.get('id', ''))

        # Extract base document ID (remove chunk suffix)
        # e.g., "chunk_doc123_1" -> "doc123"
        if doc_id.startswith('chunk_'):
            parts = doc_id.split('_')
            if len(parts) >= 2:
                doc_id = parts[1]  # Get document part

        doc_chunks[doc_id].append(result)

    # Select results ensuring document diversity
    selected = []
    remaining_slots = top_k

    # Round 1: Take best chunk from each document
    for doc_id, chunks in sorted(doc_chunks.items(), key=lambda x: max(c.get('score', 0) for c in x[1]), reverse=True):
        if remaining_slots <= 0:
            break

        # Take best chunk from this document
        best_chunk = max(chunks, key=lambda x: x.get('rrf_score') or x.get('score', 0))
        selected.append(best_chunk)
        chunks.remove(best_chunk)
        remaining_slots -= 1

    # Round 2: Fill remaining slots (if max_chunks_per_doc > 1)
    if max_chunks_per_doc > 1:
        for round_num in range(2, max_chunks_per_doc + 1):
            if remaining_slots <= 0:
                break

            for doc_id, chunks in sorted(doc_chunks.items(), key=lambda x: max((c.get('score', 0) for c in x[1]), default=0), reverse=True):
                if remaining_slots <= 0:
                    break

                if len(chunks) > 0:
                    # Take next best chunk from this document
                    next_chunk = max(chunks, key=lambda x: x.get('rrf_score') or x.get('score', 0))
                    selected.append(next_chunk)
                    chunks.remove(next_chunk)
                    remaining_slots -= 1

    return selected[:top_k]


def count_documents(results: List[Dict], doc_key: str = 's3_key') -> Dict:
    """
    Count unique documents and chunks per document in results

    Returns:
        {
            'total_results': int,
            'unique_documents': int,
            'chunks_per_doc': {doc_id: count},
            'max_chunks_from_one_doc': int
        }
    """
    doc_chunks = defaultdict(int)

    for result in results:
        metadata = result.get('metadata', {})
        doc_id = metadata.get(doc_key, result.get('id', ''))

        # Extract base document ID
        if doc_id.startswith('chunk_'):
            parts = doc_id.split('_')
            if len(parts) >= 2:
                doc_id = parts[1]

        doc_chunks[doc_id] += 1

    return {
        'total_results': len(results),
        'unique_documents': len(doc_chunks),
        'chunks_per_doc': dict(doc_chunks),
        'max_chunks_from_one_doc': max(doc_chunks.values()) if doc_chunks else 0
    }


def main():
    """Test document diversity"""
    # Simulate results with multiple chunks from same document
    test_results = [
        # 3 chunks from Document A (high scores)
        {'id': 'chunk_docA_1', 'score': 0.95, 'metadata': {'s3_key': 'docs/docA.txt', 'title': 'Document A'}},
        {'id': 'chunk_docA_2', 'score': 0.92, 'metadata': {'s3_key': 'docs/docA.txt', 'title': 'Document A'}},
        {'id': 'chunk_docA_3', 'score': 0.90, 'metadata': {'s3_key': 'docs/docA.txt', 'title': 'Document A'}},

        # 2 chunks from Document B (medium scores)
        {'id': 'chunk_docB_1', 'score': 0.88, 'metadata': {'s3_key': 'docs/docB.txt', 'title': 'Document B'}},
        {'id': 'chunk_docB_2', 'score': 0.85, 'metadata': {'s3_key': 'docs/docB.txt', 'title': 'Document B'}},

        # 1 chunk from Document C
        {'id': 'chunk_docC_1', 'score': 0.83, 'metadata': {'s3_key': 'docs/docC.txt', 'title': 'Document C'}},

        # 2 chunks from Document D
        {'id': 'chunk_docD_1', 'score': 0.80, 'metadata': {'s3_key': 'docs/docD.txt', 'title': 'Document D'}},
        {'id': 'chunk_docD_2', 'score': 0.78, 'metadata': {'s3_key': 'docs/docD.txt', 'title': 'Document D'}},
    ]

    print("="*60)
    print("ORIGINAL RESULTS (8 chunks from 4 documents)")
    print("="*60)
    stats = count_documents(test_results)
    print(f"Total results: {stats['total_results']}")
    print(f"Unique documents: {stats['unique_documents']}")
    print(f"Max chunks from one doc: {stats['max_chunks_from_one_doc']}")
    print("\nChunks per document:")
    for doc, count in stats['chunks_per_doc'].items():
        print(f"  {doc}: {count} chunks")

    print("\n" + "="*60)
    print("AFTER DIVERSITY (max 1 chunk per doc, top_k=5)")
    print("="*60)
    diversified = diversify_by_document(test_results, top_k=5, max_chunks_per_doc=1)
    print(f"Results: {len(diversified)}")
    for i, r in enumerate(diversified, 1):
        print(f"  {i}. {r['metadata']['title']} (chunk {r['id']}, score={r['score']:.2f})")

    stats = count_documents(diversified)
    print(f"\nUnique documents: {stats['unique_documents']}")
    print(f"Max chunks from one doc: {stats['max_chunks_from_one_doc']}")

    print("\n" + "="*60)
    print("AFTER DIVERSITY (max 2 chunks per doc, top_k=5)")
    print("="*60)
    diversified2 = diversify_by_document(test_results, top_k=5, max_chunks_per_doc=2)
    print(f"Results: {len(diversified2)}")
    for i, r in enumerate(diversified2, 1):
        print(f"  {i}. {r['metadata']['title']} (chunk {r['id']}, score={r['score']:.2f})")

    stats2 = count_documents(diversified2)
    print(f"\nUnique documents: {stats2['unique_documents']}")
    print(f"Max chunks from one doc: {stats2['max_chunks_from_one_doc']}")


if __name__ == "__main__":
    main()
