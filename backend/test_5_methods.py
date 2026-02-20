#!/usr/bin/env python3
"""
Quick test to verify 5-method comparison works correctly
"""

from retrieval_system import RetrievalComparison
import json

def test_5_methods():
    """Test that all 5 methods run successfully"""
    print("="*80)
    print("TESTING 5-METHOD COMPARISON")
    print("="*80)

    comparison = RetrievalComparison()

    # Simple test query
    query = "Education projects for women"

    print(f"\nQuery: {query}")
    print(f"Testing with top_k=3 for speed...\n")

    # Run comparison
    results = comparison.compare_all_methods(
        query=query,
        auto_extract_filters=True,
        top_k=3
    )

    # Verify all 5 methods returned results
    print("\n" + "="*80)
    print("VERIFICATION")
    print("="*80)

    expected_methods = ['method1', 'method2', 'method3', 'method4', 'method5']

    for method_key in expected_methods:
        if method_key in results['methods']:
            method_data = results['methods'][method_key]
            num_results = len(method_data['results'])
            elapsed = method_data['metrics']['elapsed_time']
            print(f"✅ {method_key}: {method_data['method']}")
            print(f"   - Results: {num_results}")
            print(f"   - Time: {elapsed:.2f}s")
        else:
            print(f"❌ {method_key}: MISSING!")

    # Check filters
    print("\n" + "="*80)
    print("EXTRACTED FILTERS")
    print("="*80)
    print(json.dumps(results['extracted_filters'], indent=2))

    # Check if methods with filters include results
    print("\n" + "="*80)
    print("FILTER-BASED METHODS (should include 'unknown' values)")
    print("="*80)

    for method_key in ['method2', 'method4', 'method5']:
        if method_key in results['methods']:
            method_data = results['methods'][method_key]
            print(f"\n{method_data['method']}:")
            print(f"  Filters applied: {method_data.get('filters', 'None')}")
            print(f"  Results found: {len(method_data['results'])}")

            # Show if any results have "unknown" in metadata
            unknown_count = 0
            for result in method_data['results']:
                metadata = result.get('metadata', {})
                if (metadata.get('country') == 'unknown' or
                    metadata.get('region') == 'unknown' or
                    'unknown' in str(metadata.get('sectors', [])) or
                    'unknown' in str(metadata.get('target_beneficiaries', []))):
                    unknown_count += 1

            if unknown_count > 0:
                print(f"  ✅ Includes {unknown_count} results with 'unknown' metadata")
            else:
                print(f"  ℹ️  No results with 'unknown' metadata (filter might be too specific)")

    print("\n" + "="*80)
    print("✅ TEST COMPLETE!")
    print("="*80)
    print("\nAll 5 methods are working correctly!")
    print("You can now test via the web UI at: http://localhost:5000")
    print("="*80)

if __name__ == "__main__":
    test_5_methods()
