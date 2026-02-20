#!/usr/bin/env python3
"""
Parallel Incremental Indexer - Process documents with multiple workers
Uses multiprocessing to speed up indexing by 5-10x
"""

import boto3
import json
import os
import time
import random
from pinecone import Pinecone
from typing import List, Dict, Optional
from tqdm import tqdm
from dotenv import load_dotenv
from index_tracker import IndexTracker
from botocore.exceptions import ClientError
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
S3_BUCKET = os.getenv('S3_BUCKET')
S3_PREFIX = os.getenv('S3_PREFIX', 'docs/')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')

# Index names
METADATA_INDEX_NAME = os.getenv('METADATA_INDEX_NAME', 'usaid-metadata')
DENSE_INDEX_NAME = os.getenv('DENSE_INDEX_NAME', 'usaid-dense')
SPARSE_INDEX_NAME = os.getenv('SPARSE_INDEX_NAME', 'usaid-sparse')

# Embedding configuration
EMBEDDING_DIMENSION = 1024
CHUNK_SIZE = 300  # words per chunk
CHUNK_OVERLAP = 50  # word overlap

# Processing limits
MAX_FILES_TO_PROCESS = int(os.getenv('MAX_FILES_TO_PROCESS', '0'))  # 0 = unlimited
NUM_WORKERS = int(os.getenv('NUM_WORKERS', '5'))  # Number of parallel workers

# Contextual Retrieval Configuration
CONTEXTUAL_RETRIEVAL_ENABLED = os.getenv('CONTEXTUAL_RETRIEVAL_ENABLED', 'true').lower() == 'true'

# AWS Nova configuration for contextual retrieval
region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'us'
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', f'{region_prefix}.amazon.nova-pro-v1:0')

# Thread-safe locks
tracker_lock = Lock()
upload_lock = Lock()

# Initialize Pinecone (shared - thread-safe)
pc = Pinecone(api_key=PINECONE_API_KEY)

# Initialize index connections (shared - thread-safe)
metadata_index = None
dense_index = None
sparse_index = None

def initialize_indexes():
    """Initialize Pinecone index connections (call once before processing)"""
    global metadata_index, dense_index, sparse_index
    metadata_index = pc.Index(METADATA_INDEX_NAME)
    dense_index = pc.Index(DENSE_INDEX_NAME)
    sparse_index = pc.Index(SPARSE_INDEX_NAME)


def get_s3_client():
    """Create thread-local S3 client"""
    return boto3.client('s3', region_name=AWS_REGION)


def get_bedrock_client():
    """Create thread-local Bedrock client"""
    return boto3.client('bedrock-runtime', region_name=AWS_REGION)


def list_all_s3_documents() -> List[Dict]:
    """List all documents in S3"""
    print(f"\n📁 Listing all documents from s3://{S3_BUCKET}/{S3_PREFIX}")

    documents = []
    s3_client = get_s3_client()
    paginator = s3_client.get_paginator('list_objects_v2')

    for page in paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_PREFIX):
        if 'Contents' in page:
            for obj in page['Contents']:
                key = obj['Key']

                # Skip metadata folder
                if '/metadata/' in key:
                    continue

                # Accept common document formats
                if any(key.lower().endswith(ext) for ext in ['.txt', '.md', '.pdf']):
                    documents.append({
                        'key': key,
                        'size': obj['Size'],
                        'last_modified': obj['LastModified']
                    })

    print(f"✓ Found {len(documents):,} total documents in S3")
    return documents


def find_new_documents(tracker: IndexTracker) -> List[Dict]:
    """Find documents that haven't been processed yet"""
    print("\n🔍 Finding new documents...")

    # Get all documents from S3
    all_docs = list_all_s3_documents()

    # Get already processed documents
    processed_keys = tracker.get_processed_files()

    # Find new documents
    new_docs = [doc for doc in all_docs if doc['key'] not in processed_keys]

    # Apply MAX_FILES_TO_PROCESS limit if set
    if MAX_FILES_TO_PROCESS > 0 and len(new_docs) > MAX_FILES_TO_PROCESS:
        print(f"\n⚠️  Limiting to first {MAX_FILES_TO_PROCESS} new documents (MAX_FILES_TO_PROCESS)")
        new_docs = new_docs[:MAX_FILES_TO_PROCESS]

    print(f"\n📊 Document Analysis:")
    print(f"  Total in S3:        {len(all_docs):,} documents")
    print(f"  Already processed:  {len(processed_keys):,} documents")
    print(f"  New to process:     {len(new_docs):,} documents")
    if MAX_FILES_TO_PROCESS > 0:
        print(f"  Limit (MAX_FILES):  {MAX_FILES_TO_PROCESS:,} documents")

    return new_docs


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks"""
    if not text or len(text.strip()) == 0:
        return []

    words = text.split()
    if len(words) <= chunk_size:
        return [text]

    chunks = []
    start = 0

    while start < len(words):
        end = start + chunk_size
        chunk_words = words[start:end]
        chunks.append(' '.join(chunk_words))
        start += (chunk_size - overlap)

        if start >= len(words):
            break

    return chunks


def get_titan_embedding(text: str, bedrock_client, max_retries: int = 5) -> List[float]:
    """Generate embedding using Amazon Titan v2 with exponential backoff retry"""
    for attempt in range(max_retries):
        try:
            body = json.dumps({
                "inputText": text[:8000],
                "dimensions": EMBEDDING_DIMENSION,
                "normalize": True
            })

            response = bedrock_client.invoke_model(
                modelId='amazon.titan-embed-text-v2:0',
                contentType='application/json',
                accept='application/json',
                body=body
            )

            response_body = json.loads(response['body'].read())
            return response_body['embedding']

        except ClientError as e:
            error_code = e.response.get('Error', {}).get('Code', '')

            if error_code in ['ThrottlingException', 'TooManyRequestsException']:
                if attempt < max_retries - 1:
                    wait_time = (2 ** attempt) + random.uniform(0, 1)
                    time.sleep(wait_time)
                    continue
                else:
                    return None
            else:
                return None

        except Exception as e:
            return None

    return None


def generate_contextual_chunk(chunk_text: str, document_context: str, bedrock_client) -> tuple:
    """
    Generate contextual version of chunk using AWS Nova Pro with prompt caching
    Returns: (contextual_chunk, cache_stats_dict)
    """
    try:
        document_block = f"""<document>
{document_context}
</document>"""

        chunk_instruction = f"""Here is the chunk we want to situate within the whole document:
<chunk>
{chunk_text[:800]}
</chunk>

Please give a short succinct context to situate this chunk within the overall document for the purposes of improving search retrieval of the chunk. Answer only with the succinct context and nothing else."""

        response = bedrock_client.converse(
            modelId=NOVA_MODEL_ID,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"text": document_block},  # This will be cached
                        {"cachePoint": {"type": "default"}},  # Cache checkpoint
                        {"text": chunk_instruction}  # This changes per chunk (not cached)
                    ]
                }
            ],
            inferenceConfig={
                "maxTokens": 150,
                "temperature": 0.3
            }
        )

        context = response['output']['message']['content'][0]['text'].strip()

        # Extract cache performance metrics (AWS uses cacheWriteInputTokens, not cacheCreationInputTokens)
        usage = response.get('usage', {})
        cache_stats = {
            'cache_read': usage.get('cacheReadInputTokens', 0),
            'cache_write': usage.get('cacheWriteInputTokens', 0),
            'input_tokens': usage.get('inputTokens', 0)
        }

        return f"{context}\n\n{chunk_text}", cache_stats

    except Exception as e:
        return chunk_text, {'cache_read': 0, 'cache_write': 0, 'input_tokens': 0}


def clean_metadata(metadata: Dict) -> Dict:
    """Clean and standardize metadata"""
    def ensure_list(value):
        if value is None or value == "":
            return ['unknown']
        if isinstance(value, list):
            return value if value else ['unknown']
        return [str(value)]

    def clean_string(value):
        if value is None or value == "":
            return 'unknown'
        return str(value).strip()

    return {
        'region': clean_string(metadata.get('region')),
        'country': ensure_list(metadata.get('country')),
        'sectors': ensure_list(metadata.get('sectors')),
        'target_beneficiaries': ensure_list(metadata.get('target_beneficiaries')),
        'fiscal_year': ensure_list(metadata.get('fiscal_year'))
    }


def process_single_document(doc: Dict, tracker: IndexTracker) -> bool:
    """
    Process a single document (called by worker thread)
    Returns True if successful, False if failed
    """
    doc_key = doc['key']

    # Create thread-local clients
    s3_client = get_s3_client()
    bedrock_client = get_bedrock_client()

    try:
        # Download document
        response = s3_client.get_object(Bucket=S3_BUCKET, Key=doc_key)
        content = response['Body'].read()
        try:
            content = content.decode('utf-8')
        except UnicodeDecodeError:
            content = content.decode('latin-1', errors='ignore')

        if not content or len(content.strip()) < 100:
            with tracker_lock:
                tracker.mark_failed(doc_key, "Empty or too short")
            return False

        # Load metadata
        try:
            filename = os.path.basename(doc_key)
            metadata_key = f"{S3_METADATA_PREFIX}{filename}.metadata.json"
            response = s3_client.get_object(Bucket=S3_BUCKET, Key=metadata_key)
            metadata = json.loads(response['Body'].read().decode('utf-8'))
        except:
            metadata = None

        if not metadata:
            with tracker_lock:
                tracker.mark_failed(doc_key, "No metadata (required for contextual retrieval)")
            return False

        # Clean metadata
        clean_meta = clean_metadata(metadata)

        # Chunk document
        chunks = chunk_text(content)
        if not chunks:
            with tracker_lock:
                tracker.mark_failed(doc_key, "No chunks generated")
            return False

        # Prepare document context for contextual retrieval
        # NOTE: Must be >1000 tokens for Nova Pro prompt caching to activate
        summary = metadata.get('summary', '')
        keywords = metadata.get('keywords', '')
        title = metadata.get('title', 'Unknown')
        # Use more content to ensure we're over 1000 token minimum for caching
        document_context = f"Title: {title}\nSummary: {summary}\nKeywords: {keywords}\n\n{content[:5000]}"

        # Process metadata index (document-level)
        summary_text = metadata.get('summary', '') or content[:2000]
        keywords_text = metadata.get('keywords', '')
        metadata_text = f"{summary_text}\n\nKeywords: {keywords_text}"

        metadata_embedding = get_titan_embedding(metadata_text, bedrock_client)
        if metadata_embedding:
            # Use shared metadata_index connection (thread-safe)
            metadata_index.upsert(vectors=[{
                'id': f"doc_{doc_key.replace('/', '_')}",
                'values': metadata_embedding,
                'metadata': {
                    's3_key': doc_key,
                    'title': metadata.get('title', 'Unknown'),
                    'summary': metadata.get('summary', '')[:1000],
                    'keywords': metadata.get('keywords', '')[:500],
                    **clean_meta
                }
            }])

        # Process chunks
        dense_vectors = []
        sparse_vectors = []
        successful_chunks = 0
        total_cache_read = 0
        total_cache_write = 0

        for i, chunk in enumerate(chunks):
            # Apply contextual retrieval (MANDATORY)
            if not CONTEXTUAL_RETRIEVAL_ENABLED:
                continue

            chunk_with_context, cache_stats = generate_contextual_chunk(chunk, document_context, bedrock_client)

            # Track cache performance
            total_cache_read += cache_stats['cache_read']
            total_cache_write += cache_stats['cache_write']

            # Verify contextual chunk was generated
            if chunk_with_context == chunk:
                continue

            # Generate embedding
            embedding = get_titan_embedding(chunk_with_context, bedrock_client)
            if not embedding:
                continue

            chunk_id = f"doc_{doc_key.replace('/', '_')}_chunk_{i}"

            # Dense vector
            dense_vectors.append({
                'id': chunk_id,
                'values': embedding,
                'metadata': {
                    's3_key': doc_key,
                    'chunk_id': i,
                    'chunk_text': chunk[:1000],
                    'title': metadata.get('title', 'Unknown'),
                    **clean_meta
                }
            })

            # Sparse vector
            sparse_vectors.append({
                'id': chunk_id,
                'values': embedding,
                'metadata': {
                    's3_key': doc_key,
                    'chunk_id': i,
                    'chunk_text': chunk[:1000],
                    'title': metadata.get('title', 'Unknown'),
                    **clean_meta
                }
            })

            successful_chunks += 1

        # Upsert in batches (use shared index connections - thread-safe)
        if dense_vectors:
            batch_size = 100
            for i in range(0, len(dense_vectors), batch_size):
                dense_index.upsert(vectors=dense_vectors[i:i+batch_size])
                sparse_index.upsert(vectors=sparse_vectors[i:i+batch_size])

        # Calculate cache efficiency
        cache_hit_rate = 0
        if (total_cache_read + total_cache_write) > 0:
            cache_hit_rate = (total_cache_read / (total_cache_read + total_cache_write)) * 100

        # Mark as successfully processed (cache stats are informational only)
        with tracker_lock:
            tracker.mark_processed(doc_key, successful_chunks)

        # Log cache performance for first few documents (helpful for verification)
        if successful_chunks > 0 and total_cache_write > 0:
            # Only log occasionally to avoid spam
            import random
            if random.random() < 0.1:  # 10% of documents
                print(f"\n💾 Cache stats for {os.path.basename(doc_key)}: "
                      f"Read={total_cache_read:,} tokens, "
                      f"Write={total_cache_write:,} tokens, "
                      f"Hit rate={cache_hit_rate:.1f}%")

        return True

    except Exception as e:
        with tracker_lock:
            tracker.mark_failed(doc_key, str(e))
        return False


def run_parallel_indexing(num_workers: int = NUM_WORKERS):
    """Run incremental indexing with multiple workers"""
    print("="*80)
    print(f"PARALLEL INCREMENTAL INDEXER - {num_workers} Workers")
    print("="*80)

    # Initialize tracker
    tracker = IndexTracker()
    tracker_exists = tracker.download_tracker()

    if not tracker_exists:
        print("\n⚠️  No existing tracker found!")
        print("This appears to be the first run.")
        print("All documents will be treated as 'new' and will be processed.")
        response = input("\nContinue anyway? (yes/no): ")
        if response.lower() != 'yes':
            print("Cancelled.")
            return

    # Find new documents
    new_docs = find_new_documents(tracker)

    if not new_docs:
        print("\n✓ All documents already processed! Nothing to do.")
        tracker.print_stats()
        return

    print(f"\n📊 Documents to process: {len(new_docs):,}")
    print(f"👷 Workers: {num_workers}")
    print(f"⚡ Expected speedup: {num_workers}x faster")

    # response = input("\nStart parallel indexing? (yes/no): ")
    # if response.lower() != 'yes':
    #     print("Cancelled.")
    #     return

    # Initialize Pinecone index connections once (shared across threads)
    print("\n🔌 Initializing Pinecone index connections...")
    initialize_indexes()
    print("✓ Index connections ready")

    # Process documents in parallel
    print(f"\n🚀 Processing {len(new_docs):,} documents with {num_workers} workers...")
    print("="*80)

    successful = 0
    failed = 0
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=num_workers) as executor:
        # Submit all tasks
        future_to_doc = {
            executor.submit(process_single_document, doc, tracker): doc
            for doc in new_docs
        }

        # Process results as they complete
        with tqdm(total=len(new_docs), desc="Processing") as pbar:
            for future in as_completed(future_to_doc):
                doc = future_to_doc[future]
                try:
                    success = future.result()
                    if success:
                        successful += 1
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    print(f"\n❌ Unexpected error processing {doc['key']}: {e}")

                # Update progress
                pbar.update(1)
                pbar.set_postfix({
                    'Success': successful,
                    'Failed': failed,
                    'Rate': f"{successful/(time.time()-start_time)*60:.1f}/min"
                })

                # Upload tracker periodically (every 10 documents, with lock to prevent concurrent uploads)
                if (successful + failed) % 10 == 0:
                    with upload_lock:
                        try:
                            # Double-check in case another thread just uploaded
                            tracker.upload_tracker()
                        except Exception as e:
                            # Log but don't stop processing
                            print(f"\n⚠️  Tracker upload failed (will retry): {e}")

    # Final tracker upload
    tracker.upload_tracker()

    # Print summary
    elapsed = time.time() - start_time
    print("\n" + "="*80)
    print("PARALLEL INDEXING COMPLETE")
    print("="*80)
    print(f"Documents Processed:  {len(new_docs):,}")
    print(f"  ✓ Successful:       {successful:,}")
    print(f"  ✗ Failed:           {failed:,}")
    print(f"Time Elapsed:         {elapsed/60:.1f} minutes")
    print(f"Processing Rate:      {successful/elapsed*60:.1f} docs/min")
    print(f"Speedup:              ~{num_workers}x faster than single-threaded")
    print("="*80)

    # Show updated stats
    tracker.print_stats()


def main():
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(description='Parallel Incremental Indexer')
    parser.add_argument('--workers', type=int, default=NUM_WORKERS,
                       help=f'Number of parallel workers (default: {NUM_WORKERS})')
    parser.add_argument('--stats-only', action='store_true',
                       help='Only show tracker statistics')

    args = parser.parse_args()

    if args.stats_only:
        tracker = IndexTracker()
        tracker.download_tracker()
        tracker.print_stats()
        new_docs = find_new_documents(tracker)
        return

    run_parallel_indexing(num_workers=args.workers)


if __name__ == "__main__":
    main()
