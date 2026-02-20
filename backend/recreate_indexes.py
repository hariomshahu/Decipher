#!/usr/bin/env python3
"""
Helper script to delete old indexes and recreate them with proper chunking
Run this if your indexes only have 15 vectors (should have 900-1200 for chunks)
"""

import os
from dotenv import load_dotenv
from pinecone import Pinecone
import time

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
METADATA_INDEX_NAME = os.getenv('METADATA_INDEX_NAME', 'usaid-metadata')
DENSE_INDEX_NAME = os.getenv('DENSE_INDEX_NAME', 'usaid-dense')
SPARSE_INDEX_NAME = os.getenv('SPARSE_INDEX_NAME', 'usaid-sparse')

# Initialize
pc = Pinecone(api_key=PINECONE_API_KEY)

print("="*80)
print("PINECONE INDEX CLEANUP & RECREATION")
print("="*80)

# List existing indexes
existing = [idx['name'] for idx in pc.list_indexes()]
print(f"\n📊 Current indexes: {existing}")

# Delete old indexes if they exist
indexes_to_delete = [METADATA_INDEX_NAME, DENSE_INDEX_NAME, SPARSE_INDEX_NAME]

for idx_name in indexes_to_delete:
    if idx_name in existing:
        print(f"\n🗑️  Deleting {idx_name}...")
        try:
            pc.delete_index(idx_name)
            print(f"   ✓ Deleted")
            time.sleep(3)  # Wait for deletion
        except Exception as e:
            print(f"   ⚠️  Error: {e}")
    else:
        print(f"\n✓ {idx_name} doesn't exist (nothing to delete)")

print("\n" + "="*80)
print("✅ CLEANUP COMPLETE")
print("="*80)
print("\nNow run: python simple_index_creator.py")
print("\nThis will:")
print("  1. Create all 3 indexes")
print("  2. Chunk your 15 documents into ~900-1200 chunks")
print("  3. Generate embeddings for each chunk")
print("  4. Populate all indexes correctly")
print("\nExpected results:")
print("  • usaid-metadata-demo: 15 vectors (1 per doc)")
print("  • usaid-dense-demo: ~900-1200 vectors (chunks)")
print("  • usaid-sparse-demo: ~900-1200 vectors (chunks)")
print("="*80)




