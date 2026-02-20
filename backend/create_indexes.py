#!/usr/bin/env python3
"""
Create Pinecone Indexes for Production
Run this BEFORE the first indexing run
"""

import os
import time
from pinecone import Pinecone, ServerlessSpec
from dotenv import load_dotenv

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
METADATA_INDEX_NAME = os.getenv('METADATA_INDEX_NAME')
DENSE_INDEX_NAME = os.getenv('DENSE_INDEX_NAME')
SPARSE_INDEX_NAME = os.getenv('SPARSE_INDEX_NAME')
EMBEDDING_DIMENSION = 1024

print("="*80)
print("CREATE PINECONE INDEXES FOR PRODUCTION")
print("="*80)

print(f"\nIndexes to create:")
print(f"  1. {METADATA_INDEX_NAME} (document-level)")
print(f"  2. {DENSE_INDEX_NAME} (chunk-level semantic)")
print(f"  3. {SPARSE_INDEX_NAME} (chunk-level keyword)")
print(f"\nDimension: {EMBEDDING_DIMENSION}")
print(f"Cloud: AWS")
print(f"Region: us-east-1")

response = input("\nCreate these indexes? (yes/no): ")
if response.lower() != 'yes':
    print("Cancelled.")
    exit(0)

# Initialize Pinecone
pc = Pinecone(api_key=PINECONE_API_KEY)

# Get existing indexes
existing = [idx['name'] for idx in pc.list_indexes()]

def create_index(name: str, description: str):
    """Create a Pinecone index if it doesn't exist"""
    print(f"\n📊 Creating {description}: {name}")

    if name in existing:
        print(f"  ⚠️  Index already exists")
        response = input(f"  Delete and recreate? (yes/no): ")
        if response.lower() == 'yes':
            print(f"  Deleting existing index...")
            pc.delete_index(name)
            time.sleep(5)
        else:
            print(f"  Skipping (keeping existing index)")
            return

    print(f"  Creating index...")
    pc.create_index(
        name=name,
        dimension=EMBEDDING_DIMENSION,
        metric='cosine',
        spec=ServerlessSpec(cloud='aws', region='us-east-1')
    )

    # Wait for index to be ready
    print(f"  Waiting for index to be ready...")
    while not pc.describe_index(name).status['ready']:
        time.sleep(2)

    print(f"  ✓ Index created and ready")

# Create all three indexes
create_index(METADATA_INDEX_NAME, "Metadata Index (Document-Level)")
create_index(DENSE_INDEX_NAME, "Dense Index (Chunk-Level Semantic)")
create_index(SPARSE_INDEX_NAME, "Sparse Index (Chunk-Level Keyword)")

print("\n" + "="*80)
print("✅ ALL INDEXES CREATED SUCCESSFULLY")
print("="*80)

# Verify indexes
print("\nVerifying indexes...")
for name in [METADATA_INDEX_NAME, DENSE_INDEX_NAME, SPARSE_INDEX_NAME]:
    try:
        index = pc.Index(name)
        stats = index.describe_index_stats()
        print(f"✓ {name}: Ready (dimension={stats['dimension']})")
    except Exception as e:
        print(f"❌ {name}: Error - {e}")

print("\n" + "="*80)
print("READY TO START INDEXING")
print("="*80)
print("\nNext step:")
print("  python3 incremental_indexer.py")
print("\nThis will process the first 100 documents (MAX_FILES_TO_PROCESS=100 in .env)")
print("="*80)
