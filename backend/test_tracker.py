#!/usr/bin/env python3
"""
Quick test to verify tracker system works
"""

from index_tracker import IndexTracker
import json

def test_tracker():
    """Test tracker functionality"""
    print("="*80)
    print("TESTING INDEX TRACKER")
    print("="*80)

    # Test 1: Initialize tracker
    print("\n1. Testing tracker initialization...")
    tracker = IndexTracker()
    print("✓ Tracker initialized")

    # Test 2: Try to download existing tracker
    print("\n2. Testing tracker download from S3...")
    exists = tracker.download_tracker()

    if exists:
        print("✓ Existing tracker found in S3")
        tracker.print_stats()

        # Show sample processed files
        processed = list(tracker.get_processed_files())
        if processed:
            print(f"\nSample processed files (showing first 5):")
            for key in processed[:5]:
                data = tracker.tracker_data['processed_files'][key]
                print(f"  • {key}")
                print(f"    Chunks: {data.get('chunks', 0)}, Status: {data.get('status')}")

        # Show failed files
        failed = tracker.get_failed_files()
        if failed:
            print(f"\n⚠️  Failed files ({len(failed)}):")
            for f in failed[:5]:
                print(f"  • {f['key']}")
                print(f"    Error: {f['error']}")

        print("\n" + "="*80)
        print("✅ TRACKER TEST COMPLETE - System is ready to use!")
        print("="*80)
        print("\nNext steps:")
        print("  1. Check what's new: python3 incremental_indexer.py --stats-only")
        print("  2. Process new docs: python3 incremental_indexer.py")

    else:
        print("ℹ️  No existing tracker found in S3")
        print("\nThis is normal if:")
        print("  • First time running the system")
        print("  • You haven't run the full indexer yet")
        print("  • Tracker was deleted")

        print("\n" + "="*80)
        print("WHAT TO DO NEXT")
        print("="*80)
        print("\nOption 1: Create tracker with test data")
        print("  1. Run: python3 simple_index_creator.py")
        print("  2. This will create the tracker automatically")

        print("\nOption 2: Create empty tracker manually")
        response = input("\nCreate empty tracker now? (yes/no): ")
        if response.lower() == 'yes':
            # Create and upload empty tracker
            tracker.tracker_data['last_updated'] = None
            tracker.tracker_data['total_processed'] = 0
            tracker.tracker_data['processed_files'] = {}

            try:
                tracker.upload_tracker()
                print("\n✓ Empty tracker created in S3")
                print(f"Location: s3://{tracker.tracker_data.get('s3_bucket', 'N/A')}/index_tracker/processed_files.json")
                print("\nYou can now use the incremental indexer!")
            except Exception as e:
                print(f"\n❌ Failed to create tracker: {e}")
                print("Please check your AWS credentials and S3 bucket configuration")
        else:
            print("\nSkipped. Run full indexer first to create tracker.")

def test_tracker_operations():
    """Test tracker CRUD operations"""
    print("\n" + "="*80)
    print("TESTING TRACKER OPERATIONS")
    print("="*80)

    tracker = IndexTracker()

    # Test marking documents
    print("\n3. Testing mark_processed()...")
    tracker.mark_processed('test_doc1.pdf', num_chunks=10)
    assert tracker.is_processed('test_doc1.pdf')
    print("✓ mark_processed() works")

    print("\n4. Testing mark_failed()...")
    tracker.mark_failed('test_doc2.pdf', 'Test error')
    assert tracker.is_processed('test_doc2.pdf')
    print("✓ mark_failed() works")

    print("\n5. Testing get_processed_files()...")
    processed = tracker.get_processed_files()
    assert 'test_doc1.pdf' in processed
    assert 'test_doc2.pdf' in processed
    print(f"✓ Found {len(processed)} processed files")

    print("\n6. Testing get_failed_files()...")
    failed = tracker.get_failed_files()
    assert len(failed) >= 1
    print(f"✓ Found {len(failed)} failed files")

    print("\n7. Testing get_stats()...")
    stats = tracker.get_stats()
    print(f"✓ Stats: {stats['total_processed']} total, {stats['successful']} successful, {stats['failed']} failed")

    print("\n" + "="*80)
    print("✅ ALL TRACKER OPERATIONS WORKING")
    print("="*80)


if __name__ == "__main__":
    test_tracker()

    # Uncomment to test operations
    # test_tracker_operations()
