#!/usr/bin/env python3
"""
Deduplication utilities for RAG retrieval results

Implements:
1. Exact deduplication (by ID)
2. Semantic deduplication (by embedding similarity)
3. Maximal Marginal Relevance (MMR) for diversity
"""

from typing import List, Dict
import numpy as np


def deduplicate_exact(results: List[Dict]) -> List[Dict]:
    """
    Remove exact duplicate results by ID

    Args:
        results: List of retrieval results with 'id' field

    Returns:
        Deduplicated results (preserves order, keeps first occurrence)
    """
    seen_ids = set()
    deduplicated = []

    for result in results:
        result_id = result.get('id')

        if result_id and result_id not in seen_ids:
            seen_ids.add(result_id)
            deduplicated.append(result)
        elif not result_id:
            # Keep results without ID
            deduplicated.append(result)

    return deduplicated


def cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    """Calculate cosine similarity between two vectors"""
    vec1 = np.array(vec1)
    vec2 = np.array(vec2)

    dot_product = np.dot(vec1, vec2)
    norm1 = np.linalg.norm(vec1)
    norm2 = np.linalg.norm(vec2)

    if norm1 == 0 or norm2 == 0:
        return 0.0

    return dot_product / (norm1 * norm2)


def deduplicate_semantic(results: List[Dict],
                         threshold: float = 0.95,
                         embedding_key: str = 'values') -> List[Dict]:
    """
    Remove semantically similar results based on embedding similarity

    Args:
        results: List of results with embeddings
        threshold: Similarity threshold (0.95 = 95% similar)
        embedding_key: Key for embedding vector in result dict

    Returns:
        Deduplicated results
    """
    if not results:
        return []

    deduplicated = []

    for i, result in enumerate(results):
        is_duplicate = False

        # Get current embedding
        current_embedding = result.get(embedding_key)
        if not current_embedding:
            # No embedding, keep it
            deduplicated.append(result)
            continue

        # Compare with all previously selected results
        for prev_result in deduplicated:
            prev_embedding = prev_result.get(embedding_key)

            if prev_embedding:
                similarity = cosine_similarity(current_embedding, prev_embedding)

                if similarity >= threshold:
                    is_duplicate = True
                    break

        if not is_duplicate:
            deduplicated.append(result)

    return deduplicated


def mmr_rerank(results: List[Dict],
               lambda_param: float = 0.7,
               top_k: int = 10,
               score_key: str = 'score',
               embedding_key: str = 'values') -> List[Dict]:
    """
    Maximal Marginal Relevance (MMR) reranking for diversity

    MMR = λ * relevance - (1-λ) * max_similarity_to_selected

    Balances relevance and diversity:
    - λ = 1.0: Pure relevance (no diversity)
    - λ = 0.7: Balanced (recommended)
    - λ = 0.5: Equal weight
    - λ = 0.0: Pure diversity (no relevance)

    Args:
        results: List of results with scores and embeddings
        lambda_param: Relevance vs diversity trade-off (0.0-1.0)
        top_k: Number of results to return
        score_key: Key for relevance score
        embedding_key: Key for embedding vector

    Returns:
        Reranked results with diversity
    """
    if not results or len(results) == 0:
        return []

    if len(results) <= 1:
        return results

    # Filter results that have embeddings
    results_with_embeddings = [
        r for r in results if r.get(embedding_key) is not None
    ]

    if len(results_with_embeddings) == 0:
        # No embeddings, return top-k by score
        return sorted(results, key=lambda x: x.get(score_key, 0), reverse=True)[:top_k]

    # Normalize scores to 0-1 range
    scores = [r.get(score_key, 0) for r in results_with_embeddings]
    max_score = max(scores) if scores else 1.0
    min_score = min(scores) if scores else 0.0
    score_range = max_score - min_score if max_score != min_score else 1.0

    for result in results_with_embeddings:
        original_score = result.get(score_key, 0)
        result['_normalized_score'] = (original_score - min_score) / score_range if score_range > 0 else 1.0

    # MMR algorithm
    selected = []
    remaining = results_with_embeddings.copy()

    # Select first (most relevant)
    first = max(remaining, key=lambda x: x['_normalized_score'])
    selected.append(first)
    remaining.remove(first)

    # Select remaining based on MMR
    while len(selected) < top_k and remaining:
        max_mmr_score = -float('inf')
        max_mmr_result = None

        for candidate in remaining:
            # Relevance component
            relevance = candidate['_normalized_score']

            # Diversity component: max similarity to already selected
            max_sim = 0.0
            for selected_result in selected:
                sim = cosine_similarity(
                    candidate[embedding_key],
                    selected_result[embedding_key]
                )
                max_sim = max(max_sim, sim)

            # MMR score
            mmr_score = lambda_param * relevance - (1 - lambda_param) * max_sim

            if mmr_score > max_mmr_score:
                max_mmr_score = mmr_score
                max_mmr_result = candidate

        if max_mmr_result:
            selected.append(max_mmr_result)
            remaining.remove(max_mmr_result)

    # Clean up temporary normalized scores
    for result in selected:
        if '_normalized_score' in result:
            del result['_normalized_score']

    return selected


def deduplicate_and_diversify(results: List[Dict],
                               top_k: int = 10,
                               exact_dedup: bool = True,
                               semantic_dedup: bool = False,
                               semantic_threshold: float = 0.95,
                               apply_mmr: bool = True,
                               mmr_lambda: float = 0.7) -> List[Dict]:
    """
    Complete deduplication and diversification pipeline

    Recommended settings:
    - Production: exact_dedup=True, apply_mmr=True, semantic_dedup=False
    - High quality: exact_dedup=True, apply_mmr=True, semantic_dedup=True
    - Speed: exact_dedup=True, apply_mmr=False

    Args:
        results: Input results
        top_k: Number of results to return
        exact_dedup: Remove exact duplicates by ID
        semantic_dedup: Remove semantically similar results
        semantic_threshold: Threshold for semantic deduplication (0.95 = very similar)
        apply_mmr: Apply MMR for diversity
        mmr_lambda: MMR trade-off parameter

    Returns:
        Deduplicated and diversified results
    """
    if not results:
        return []

    # Step 1: Exact deduplication
    if exact_dedup:
        results = deduplicate_exact(results)

    # Step 2: Semantic deduplication (optional, can be slow)
    if semantic_dedup:
        results = deduplicate_semantic(results, threshold=semantic_threshold)

    # Step 3: MMR for diversity (recommended)
    if apply_mmr:
        results = mmr_rerank(results, lambda_param=mmr_lambda, top_k=top_k)
    else:
        # Just take top-k by score
        results = sorted(results, key=lambda x: x.get('score', 0), reverse=True)[:top_k]

    return results


def main():
    """Test deduplication functions"""
    # Create test results with duplicates
    test_results = [
        {'id': 'doc1', 'score': 0.95, 'values': [1.0, 0.0, 0.0]},
        {'id': 'doc2', 'score': 0.90, 'values': [0.9, 0.1, 0.0]},  # Similar to doc1
        {'id': 'doc1', 'score': 0.85, 'values': [1.0, 0.0, 0.0]},  # Exact duplicate
        {'id': 'doc3', 'score': 0.80, 'values': [0.0, 1.0, 0.0]},
        {'id': 'doc4', 'score': 0.75, 'values': [0.0, 0.9, 0.1]},  # Similar to doc3
        {'id': 'doc5', 'score': 0.70, 'values': [0.0, 0.0, 1.0]},
    ]

    print("Original results:", len(test_results))
    for i, r in enumerate(test_results, 1):
        print(f"  {i}. ID: {r['id']}, Score: {r['score']:.2f}")

    print("\n" + "="*60)
    print("1. Exact Deduplication")
    print("="*60)
    exact_dedup = deduplicate_exact(test_results)
    print(f"Results: {len(exact_dedup)}")
    for i, r in enumerate(exact_dedup, 1):
        print(f"  {i}. ID: {r['id']}, Score: {r['score']:.2f}")

    print("\n" + "="*60)
    print("2. Exact + Semantic Deduplication (threshold=0.95)")
    print("="*60)
    semantic_dedup = deduplicate_semantic(exact_dedup, threshold=0.95)
    print(f"Results: {len(semantic_dedup)}")
    for i, r in enumerate(semantic_dedup, 1):
        print(f"  {i}. ID: {r['id']}, Score: {r['score']:.2f}")

    print("\n" + "="*60)
    print("3. MMR Reranking (lambda=0.7, top_k=3)")
    print("="*60)
    mmr_results = mmr_rerank(exact_dedup, lambda_param=0.7, top_k=3)
    print(f"Results: {len(mmr_results)}")
    for i, r in enumerate(mmr_results, 1):
        print(f"  {i}. ID: {r['id']}, Score: {r['score']:.2f}")

    print("\n" + "="*60)
    print("4. Full Pipeline (exact + MMR)")
    print("="*60)
    final_results = deduplicate_and_diversify(
        test_results,
        top_k=3,
        exact_dedup=True,
        apply_mmr=True,
        mmr_lambda=0.7
    )
    print(f"Results: {len(final_results)}")
    for i, r in enumerate(final_results, 1):
        print(f"  {i}. ID: {r['id']}, Score: {r['score']:.2f}")


if __name__ == "__main__":
    main()
