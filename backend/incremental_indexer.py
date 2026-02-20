#!/usr/bin/env python3
"""
Incremental Indexer - Only indexes NEW documents not yet processed
Uses S3-based tracker to avoid reprocessing existing documents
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

# Contextual Retrieval Configuration
CONTEXTUAL_RETRIEVAL_ENABLED = os.getenv('CONTEXTUAL_RETRIEVAL_ENABLED', 'true').lower() == 'true'

# AWS Nova configuration for contextual retrieval
# Auto-detect region prefix for cross-region inference profile
region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'us'  # eu, us, ap, etc.
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', f'{region_prefix}.amazon.nova-pro-v1:0')

# Initialize clients
pc = Pinecone(api_key=PINECONE_API_KEY)
s3_client = boto3.client('s3', region_name=AWS_REGION)
bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)


def list_all_s3_documents() -> List[Dict]:
    """List all documents in S3"""
    print(f"\n📁 Listing all documents from s3://{S3_BUCKET}/{S3_PREFIX}")

    documents = []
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


def download_s3_document(key: str) -> str:
    """Download document from S3"""
    try:
        response = s3_client.get_object(Bucket=S3_BUCKET, Key=key)
        content = response['Body'].read()
        try:
            return content.decode('utf-8')
        except UnicodeDecodeError:
            return content.decode('latin-1', errors='ignore')
    except Exception as e:
        print(f"  ⚠ Error downloading {key}: {e}")
        return ""


def load_metadata_from_s3(doc_key: str) -> Optional[Dict]:
    """Load metadata for a document"""
    try:
        filename = os.path.basename(doc_key)
        metadata_key = f"{S3_METADATA_PREFIX}{filename}.metadata.json"

        response = s3_client.get_object(Bucket=S3_BUCKET, Key=metadata_key)
        return json.loads(response['Body'].read().decode('utf-8'))
    except:
        return None


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE,
               overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks"""
    if not text or len(text.strip()) == 0:
        return []

    # Split into words
    words = text.split()

    if len(words) <= chunk_size:
        return [text]  # Return as single chunk if short enough

    chunks = []
    start = 0

    while start < len(words):
        # Get chunk_size words starting from start position
        end = start + chunk_size
        chunk_words = words[start:end]
        chunks.append(' '.join(chunk_words))

        # Move forward by (chunk_size - overlap) to create overlap
        start += (chunk_size - overlap)

        # Prevent infinite loop
        if start >= len(words):
            break

    return chunks


def get_titan_embedding(text: str, max_retries: int = 5) -> List[float]:
    """
    Generate embedding using Amazon Titan v2 with exponential backoff retry

    Args:
        text: Text to embed (will be truncated to 8000 chars)
        max_retries: Maximum retry attempts for rate limiting (default: 5)

    Returns:
        List of floats (embedding vector) or None if all retries fail
    """
    for attempt in range(max_retries):
        try:
            body = json.dumps({
                "inputText": text[:8000],  # Titan v2 limit
                "dimensions": EMBEDDING_DIMENSION,
                "normalize": True
            })

            response = bedrock_runtime.invoke_model(
                modelId='amazon.titan-embed-text-v2:0',
                contentType='application/json',
                accept='application/json',
                body=body
            )

            response_body = json.loads(response['body'].read())
            return response_body['embedding']

        except ClientError as e:
            error_code = e.response.get('Error', {}).get('Code', '')

            # Handle throttling with exponential backoff
            if error_code in ['ThrottlingException', 'TooManyRequestsException']:
                if attempt < max_retries - 1:
                    wait_time = (2 ** attempt) + random.uniform(0, 1)
                    print(f"  ⏳ Rate limited, waiting {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})...")
                    time.sleep(wait_time)
                    continue
                else:
                    print(f"  ❌ Max retries reached for rate limiting")
                    return None
            else:
                print(f"  ❌ AWS Error: {error_code} - {e}")
                return None

        except Exception as e:
            print(f"  ❌ Error generating embedding: {e}")
            return None

    return None


def generate_contextual_chunk(chunk_text: str, document_context: str) -> str:
    """
    Generate contextual version of chunk using AWS Nova Pro with prompt caching

    Implements Anthropic's contextual retrieval with AWS Bedrock prompt caching:
    - Document context is cached (reused across all chunks in document)
    - Cache TTL: 5 minutes, resets on each use
    - First chunk: Writes to cache at standard rate
    - Subsequent chunks: Reads from cache at 90% discount

    Caching strategy:
    - Place cachePoint after static document content (reused)
    - Chunk-specific instruction comes after (not cached)
    """
    try:
        # Build document context block (this will be cached)
        document_block = f"""<document>
{document_context}
</document>"""

        # Build chunk-specific instruction (NOT cached, changes per chunk)
        chunk_instruction = f"""Here is the chunk we want to situate within the whole document:
<chunk>
{chunk_text[:800]}
</chunk>

Please give a short succinct context to situate this chunk within the overall document for the purposes of improving search retrieval of the chunk. Answer only with the succinct context and nothing else."""

        # Use Converse API with prompt caching via cachePoint
        response = bedrock_runtime.converse(
            modelId=NOVA_MODEL_ID,
            messages=[
                {
                    "role": "user",
                    "content": [
                        # Static content: document context (cached)
                        {"text": document_block},
                        # Cache checkpoint after document (Nova requires 1024+ tokens)
                        {"cachePoint": {"type": "default"}},
                        # Dynamic content: chunk-specific instruction (not cached)
                        {"text": chunk_instruction}
                    ]
                }
            ],
            inferenceConfig={
                "maxTokens": 150,
                "temperature": 0.3
            }
        )

        # Converse API returns dict directly
        context = response['output']['message']['content'][0]['text'].strip()

        # Combine context with chunk
        return f"{context}\n\n{chunk_text}"

    except Exception as e:
        print(f"  ⚠ Warning: Contextual retrieval failed, using original chunk: {e}")
        return chunk_text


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


def process_document(doc: Dict, tracker: IndexTracker,
                     metadata_index, dense_index, sparse_index) -> bool:
    """
    Process a single document and add to indexes
    Returns True if successful, False if failed
    """
    doc_key = doc['key']

    try:
        # Download document
        content = download_s3_document(doc_key)
        if not content:
            tracker.mark_failed(doc_key, "Failed to download or empty content")
            return False

        # Load metadata
        metadata = load_metadata_from_s3(doc_key)
        if not metadata:
            print(f"  ⚠ No metadata found for {doc_key}")
            metadata = {}

        # Clean metadata
        clean_meta = clean_metadata(metadata)

        # Chunk the document
        chunks = chunk_text(content)
        if not chunks:
            tracker.mark_failed(doc_key, "No chunks generated")
            return False

        # Prepare document context for contextual retrieval
        document_context = ""
        if CONTEXTUAL_RETRIEVAL_ENABLED and metadata:
            summary = metadata.get('summary', '')
            keywords = metadata.get('keywords', '')
            document_context = f"Title: {metadata.get('title', 'Unknown')}\nSummary: {summary}\nKeywords: {keywords}"

        # Process metadata index (document-level)
        summary_text = metadata.get('summary', '') or content[:2000]
        keywords_text = metadata.get('keywords', '')
        metadata_text = f"{summary_text}\n\nKeywords: {keywords_text}"

        metadata_embedding = get_titan_embedding(metadata_text)
        if metadata_embedding:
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

        # Process chunks for dense and sparse indexes
        dense_vectors = []
        sparse_vectors = []

        for i, chunk in enumerate(chunks):
            # Apply contextual retrieval (MANDATORY)
            if not CONTEXTUAL_RETRIEVAL_ENABLED:
                print(f"  ❌ Contextual retrieval is DISABLED - skipping document")
                tracker.mark_failed(doc_key, "Contextual retrieval disabled")
                return False

            if not document_context:
                print(f"  ❌ No document context available - skipping document")
                tracker.mark_failed(doc_key, "No document context")
                return False

            chunk_with_context = generate_contextual_chunk(chunk, document_context)

            # Verify contextual chunk was generated (not fallback)
            if chunk_with_context == chunk:
                print(f"  ⚠️ Contextual retrieval failed for chunk {i} - skipping")
                continue

            # Generate embedding
            embedding = get_titan_embedding(chunk_with_context)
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
                    'chunk_text': chunk[:1000],  # Store original chunk, not contextual
                    'title': metadata.get('title', 'Unknown'),
                    **clean_meta
                }
            })

            # Sparse vector (same for now, can be BM25 later)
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

        # Upsert in batches
        batch_size = 100
        for i in range(0, len(dense_vectors), batch_size):
            dense_index.upsert(vectors=dense_vectors[i:i+batch_size])
            sparse_index.upsert(vectors=sparse_vectors[i:i+batch_size])

        # Mark as successfully processed
        tracker.mark_processed(doc_key, len(chunks))
        return True

    except Exception as e:
        tracker.mark_failed(doc_key, str(e))
        print(f"  ❌ Error processing {doc_key}: {e}")
        return False


def run_incremental_indexing(force_reindex_failed: bool = False):
    """
    Main incremental indexing function
    Only processes new documents not in tracker
    """
    print("="*80)
    print("INCREMENTAL INDEXER - Only Process New Documents")
    print("="*80)

    # Initialize tracker
    tracker = IndexTracker()

    # Download existing tracker (if exists)
    tracker_exists = tracker.download_tracker()

    if not tracker_exists:
        print("\n⚠️  No existing tracker found!")
        print("This appears to be the first run.")
        print("All documents will be treated as 'new' and will be processed.")
        print("\nIf you've already indexed documents, please run the full indexer")
        print("with tracker enabled to create the initial tracking file.")
        response = input("\nContinue anyway? (yes/no): ")
        if response.lower() != 'yes':
            print("Cancelled.")
            return

    # Find new documents
    new_docs = find_new_documents(tracker)

    # Check if we should reindex failed documents
    failed_docs = []
    if force_reindex_failed:
        failed_docs = tracker.retry_failed_files()
        if failed_docs:
            print(f"\n♻️  Retrying {len(failed_docs)} previously failed documents")
            tracker.reset_failed_files()

    # Total documents to process
    total_to_process = len(new_docs) + len(failed_docs)

    if total_to_process == 0:
        print("\n✓ All documents already processed! Nothing to do.")
        tracker.print_stats()
        return

    print(f"\n📊 Documents to process: {total_to_process:,}")
    if new_docs:
        print(f"  • New documents:    {len(new_docs):,}")
    if failed_docs:
        print(f"  • Retry failed:     {len(failed_docs):,}")

    # Ask for confirmation
    print("\n" + "="*80)
    response = input("Start incremental indexing? (yes/no): ")
    if response.lower() != 'yes':
        print("Cancelled.")
        return

    # Connect to Pinecone indexes
    print(f"\n🔗 Connecting to Pinecone indexes...")
    metadata_index = pc.Index(METADATA_INDEX_NAME)
    dense_index = pc.Index(DENSE_INDEX_NAME)
    sparse_index = pc.Index(SPARSE_INDEX_NAME)
    print("✓ Connected to all indexes")

    # Process documents
    print(f"\n🚀 Processing {total_to_process:,} documents...")
    print("="*80)

    successful = 0
    failed = 0
    start_time = time.time()

    # Combine new and failed docs
    all_docs_to_process = new_docs + [{'key': key} for key in failed_docs]

    # Progress bar
    with tqdm(total=total_to_process, desc="Processing") as pbar:
        for i, doc in enumerate(all_docs_to_process):
            # Process document
            success = process_document(doc, tracker, metadata_index, dense_index, sparse_index)

            if success:
                successful += 1
            else:
                failed += 1

            # Update progress bar
            pbar.update(1)
            pbar.set_postfix({
                'Success': successful,
                'Failed': failed,
                'Rate': f"{successful/(time.time()-start_time)*60:.1f}/min"
            })

            # Upload tracker periodically (every 50 documents)
            if (i + 1) % 50 == 0:
                tracker.upload_tracker()

    # Final tracker upload
    tracker.upload_tracker()

    # Print summary
    elapsed = time.time() - start_time
    print("\n" + "="*80)
    print("INCREMENTAL INDEXING COMPLETE")
    print("="*80)
    print(f"Documents Processed:  {total_to_process:,}")
    print(f"  ✓ Successful:       {successful:,}")
    print(f"  ✗ Failed:           {failed:,}")
    print(f"Time Elapsed:         {elapsed/60:.1f} minutes")
    print(f"Processing Rate:      {successful/elapsed*60:.1f} docs/min")
    print("="*80)

    # Show updated stats
    tracker.print_stats()


def main():
    """Main entry point"""
    import argparse

    parser = argparse.ArgumentParser(description='Incremental Indexer - Only process new documents')
    parser.add_argument('--retry-failed', action='store_true',
                       help='Retry previously failed documents')
    parser.add_argument('--stats-only', action='store_true',
                       help='Only show tracker statistics, do not process')

    args = parser.parse_args()

    if args.stats_only:
        # Just show stats
        tracker = IndexTracker()
        tracker.download_tracker()
        tracker.print_stats()

        # Show sample new documents
        new_docs = find_new_documents(tracker)
        if new_docs:
            print(f"\nSample new documents (showing first 10):")
            for doc in new_docs[:10]:
                print(f"  • {doc['key']}")
                print(f"    Size: {doc['size']:,} bytes")
                print(f"    Last modified: {doc['last_modified']}")
        return

    # Run incremental indexing
    run_incremental_indexing(force_reindex_failed=args.retry_failed)


if __name__ == "__main__":
    main()
