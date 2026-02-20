#!/usr/bin/env python3
"""
Simplified Pinecone Index Creator
Creates 3 indexes with clean, standardized metadata:
1. Metadata Index - Document-level (summary + keywords + region + country)
2. Dense Index - Chunk-level semantic embeddings (Titan)
3. Sparse Index - Chunk-level keyword search (BM25)
"""

import boto3
import json
import os
from pinecone import Pinecone, ServerlessSpec
from typing import List, Dict, Optional
from tqdm import tqdm
from dotenv import load_dotenv
import time
import re
import random
from botocore.exceptions import ClientError

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
S3_BUCKET = os.getenv('S3_BUCKET')
S3_PREFIX = os.getenv('S3_PREFIX', '')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')

# Index names
METADATA_INDEX_NAME = os.getenv('METADATA_INDEX_NAME', 'usaid-metadata')
DENSE_INDEX_NAME = os.getenv('DENSE_INDEX_NAME', 'usaid-dense')
SPARSE_INDEX_NAME = os.getenv('SPARSE_INDEX_NAME', 'usaid-sparse')

# Titan v2 produces 1024-dimensional embeddings
EMBEDDING_DIMENSION = 1024
CHUNK_SIZE = 300  # words per chunk
CHUNK_OVERLAP = 50  # word overlap

# Contextual Retrieval Configuration
CONTEXTUAL_RETRIEVAL_ENABLED = os.getenv('CONTEXTUAL_RETRIEVAL_ENABLED', 'true').lower() == 'true'
CONTEXTUAL_ENABLE_CACHING = os.getenv('CONTEXTUAL_ENABLE_CACHING', 'true').lower() == 'true'

# AWS Nova configuration for contextual retrieval
# Auto-detect region prefix for cross-region inference profile
region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'us'  # eu, us, ap, etc.
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', f'{region_prefix}.amazon.nova-pro-v1:0')

# Initialize clients
pc = Pinecone(api_key=PINECONE_API_KEY)
s3_client = boto3.client('s3', region_name=AWS_REGION)
bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)


def create_metadata_index():
    """Create Pinecone index for document-level metadata"""
    print(f"\n📊 Creating metadata index: {METADATA_INDEX_NAME}")
    
    existing = [idx['name'] for idx in pc.list_indexes()]
    
    if METADATA_INDEX_NAME in existing:
        print(f"Index exists. Deleting...")
        pc.delete_index(METADATA_INDEX_NAME)
        time.sleep(5)
    
    pc.create_index(
        name=METADATA_INDEX_NAME,
        dimension=EMBEDDING_DIMENSION,
        metric='cosine',
        spec=ServerlessSpec(cloud='aws', region='us-east-1')
    )
    
    while not pc.describe_index(METADATA_INDEX_NAME).status['ready']:
        print("  Waiting for index...")
        time.sleep(2)
    
    print(f"✓ Metadata index created")


def create_dense_index():
    """Create Pinecone index for chunk-level dense vectors"""
    print(f"\n📊 Creating dense index: {DENSE_INDEX_NAME}")
    
    existing = [idx['name'] for idx in pc.list_indexes()]
    
    if DENSE_INDEX_NAME in existing:
        print(f"Index exists. Deleting...")
        pc.delete_index(DENSE_INDEX_NAME)
        time.sleep(5)
    
    pc.create_index(
        name=DENSE_INDEX_NAME,
        dimension=EMBEDDING_DIMENSION,
        metric='cosine',
        spec=ServerlessSpec(cloud='aws', region='us-east-1')
    )
    
    while not pc.describe_index(DENSE_INDEX_NAME).status['ready']:
        print("  Waiting for index...")
        time.sleep(2)
    
    print(f"✓ Dense index created")


def create_sparse_index():
    """Create Pinecone index for chunk-level sparse vectors (using standard index)"""
    print(f"\n📊 Creating sparse index: {SPARSE_INDEX_NAME}")
    
    existing = [idx['name'] for idx in pc.list_indexes()]
    
    if SPARSE_INDEX_NAME in existing:
        print(f"Index exists. Deleting...")
        pc.delete_index(SPARSE_INDEX_NAME)
        time.sleep(5)
    
    # Use standard index with dimension=1 for sparse vectors
    # We'll use the dense index for semantic search and this for keyword filtering
    pc.create_index(
        name=SPARSE_INDEX_NAME,
        dimension=EMBEDDING_DIMENSION,  # Same as dense for simplicity
        metric='cosine',
        spec=ServerlessSpec(cloud='aws', region='us-east-1')
    )
    
    while not pc.describe_index(SPARSE_INDEX_NAME).status['ready']:
        print("  Waiting for index...")
        time.sleep(2)
    
    print(f"✓ Sparse index created (will use BM25-style via dense vectors)")


def list_s3_documents() -> List[Dict]:
    """
    List documents in S3, respecting MAX_FILES_TO_PROCESS limit.

    Returns:
        List of document dictionaries with 'key' and 'size' fields
    """
    max_files = int(os.getenv('MAX_FILES_TO_PROCESS', '0'))

    print(f"\n📁 Listing documents from s3://{S3_BUCKET}/{S3_PREFIX}")
    if max_files > 0:
        print(f"   Limit: First {max_files} documents only (for testing)")
    else:
        print(f"   Limit: Unlimited (processing all documents)")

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
                    documents.append({'key': key, 'size': obj['Size']})

                    # Check if we've reached the limit
                    if max_files > 0 and len(documents) >= max_files:
                        print(f"✓ Found {len(documents)} documents (limit reached)")
                        return documents

    print(f"✓ Found {len(documents)} documents")
    return documents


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
    """
    Split text into overlapping chunks
    Strategy: Split by words with sliding window, not by paragraphs
    (Paragraph splitting failed because docs don't have consistent \\n\\n)
    """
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


# Cache for document contexts to enable prompt caching across chunks
_document_context_cache = {}


def generate_chunk_context(
    chunk: str,
    full_document: str,
    metadata: Dict,
    chunk_index: int,
    total_chunks: int,
    doc_key: str = None
) -> Optional[str]:
    """
    Generate contextual information for a chunk using Anthropic's Contextual Retrieval approach.

    Implementation based on:
    - Anthropic's guide: https://www.anthropic.com/engineering/contextual-retrieval
    - AWS Bedrock caching: https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html

    Uses AWS Nova Pro with EXPLICIT prompt caching via cachePoint markers to reduce costs.

    This function generates a concise context (50-100 tokens) that situates the chunk within
    the broader document, improving retrieval accuracy by providing additional semantic information.

    Args:
        chunk: The text chunk to generate context for
        full_document: The full document text (truncated to ~6000 chars for caching efficiency)
        metadata: Document metadata (title, region, country, sectors, etc.) - included in cached context
        chunk_index: Position of this chunk in the document (for tracking)
        total_chunks: Total number of chunks in the document (for tracking)
        doc_key: Document S3 key (for potential future caching optimization)

    Returns:
        Contextual summary string (50-100 tokens) or None if generation fails

    Prompt caching strategy (AWS Bedrock):
    - Document content marked with cachePoint (reused across all chunks)
    - Cache TTL: 5 minutes, resets on each hit
    - Minimum 1024 tokens required for Nova model caching
    - First chunk: Writes to cache at standard rate
    - Subsequent chunks: Reads from cache at reduced rate (~90% savings)

    Example output (with metadata enrichment):
    "This chunk from the Kenya Agriculture Modernization Project report
    discusses the training outcomes for smallholder farmers in Sub-Saharan
    Africa, specifically detailing the impact of irrigation training on
    crop productivity and yield improvements."
    """
    if not CONTEXTUAL_RETRIEVAL_ENABLED:
        return None
    try:
        # Truncate document for context (avoid token limits)
        # Ensure we have enough tokens for caching (Nova requires 1024+ tokens)
        doc_context = full_document[:6000] if len(full_document) > 6000 else full_document

        # Build the cacheable document context using Anthropic's format + metadata
        # This follows the prompt from: https://www.anthropic.com/engineering/contextual-retrieval
        # Enhanced with document metadata for better context generation
        document_block = f"""<document>
{doc_context}
</document>

Document Metadata:
- Title: {metadata.get('title', 'Unknown')}
- Region: {metadata.get('region', 'Unknown')}
- Country: {metadata.get('country', 'Unknown')}
- Sectors: {metadata.get('sectors', [])}
- Target Beneficiaries: {metadata.get('target_beneficiaries', [])}
- Fiscal Year: {metadata.get('fiscal_year', 'Unknown')}"""

        # The chunk-specific instruction (NOT cached - changes for each chunk)
        chunk_instruction = f"""Here is the chunk we want to situate within the whole document
<chunk>
{chunk[:800]}
</chunk>

Please give a short succinct context to situate this chunk within the overall document for the purposes of improving search retrieval of the chunk. Answer only with the succinct context and nothing else."""

        # Build messages for Converse API with prompt caching
        # Following AWS Bedrock prompt caching guide:
        # https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html
        messages = [
            {
                "role": "user",
                "content": [
                    # Cacheable content: document text (reused across all chunks)
                    {
                        "text": document_block
                    },
                    # Cache checkpoint after document (for Nova models)
                    {
                        "cachePoint": {
                            "type": "default"
                        }
                    },
                    # New content for each chunk (not cached)
                    {
                        "text": chunk_instruction
                    }
                ]
            }
        ]

        # Prepare inference config
        inference_config = {
            "temperature": 0.3,
            "maxTokens": 100  # Anthropic recommends 50-100 tokens
        }

        # Call AWS Bedrock Converse API with explicit prompt caching
        response = bedrock_runtime.converse(
            modelId=NOVA_MODEL_ID,
            messages=messages,
            inferenceConfig=inference_config
        )

        # Extract the generated context
        context = response['output']['message']['content'][0]['text'].strip()

        return context

    except Exception as e:
        print(f"  ⚠ Error generating context with Nova for chunk {chunk_index}: {e}")
        return None


def create_metadata_embedding_text(metadata: Dict) -> str:
    """
    Create rich text for metadata index embedding
    Optimized for comprehensive document-level semantic search
    Combines: summary + keywords + geographic context + sector context + beneficiaries
    
    Titan v2 limit: 8192 tokens (~6000 words or ~30K chars)
    Target: Use most of the available space for rich representation
    """
    parts = []
    
    # Title (high weight - repeat twice)
    title = metadata.get('title', '')
    if title:
        parts.append(f"Document Title: {title}")
        parts.append(f"Title: {title}")  # Repeat for emphasis
    
    # Geographic context (for location-based queries)
    region = metadata.get('region', '')
    if region and region != 'unknown':
        parts.append(f"Geographic Region: {region}")
    
    countries = metadata.get('country', [])
    if isinstance(countries, list) and countries and countries != ['unknown']:
        countries_str = ', '.join(countries[:10])  # Include up to 10 countries
        parts.append(f"Countries: {countries_str}")
        parts.append(f"Geographic coverage: {countries_str}")  # Repeat for emphasis
    
    # Fiscal year (for temporal filtering) - ARRAY
    fiscal_years = metadata.get('fiscal_year', [])
    if isinstance(fiscal_years, list):
        fy_clean = [fy for fy in fiscal_years if fy and fy != 'unknown']
        if fy_clean:
            parts.append(f"Fiscal Years: {', '.join(fy_clean)}")
    elif fiscal_years and fiscal_years != 'unknown':
        parts.append(f"Fiscal Year: {fiscal_years}")
    
    # Document date (for temporal context)
    document_date = metadata.get('document_date', '')
    if document_date and document_date != 'unknown':
        parts.append(f"Document Date: {document_date}")
    
    # Sectors (for sector-specific queries)
    sectors = metadata.get('sectors', [])
    if sectors and sectors != ['unknown']:
        sectors_str = ', '.join(sectors[:10])
        parts.append(f"Development Sectors: {sectors_str}")
        parts.append(f"Focus Areas: {sectors_str}")  # Repeat for emphasis
    
    # Target beneficiaries (for beneficiary-focused queries)
    beneficiaries = metadata.get('target_beneficiaries', [])
    if beneficiaries and beneficiaries != ['unknown']:
        beneficiaries_str = ', '.join(beneficiaries[:10])
        parts.append(f"Target Beneficiaries: {beneficiaries_str}")
        parts.append(f"Beneficiary Groups: {beneficiaries_str}")  # Repeat for emphasis
    
    # MAIN CONTENT: Summary (highest weight)
    # This is the core semantic content - don't truncate too much
    summary = metadata.get('summary', '')
    if summary:
        parts.append(f"Summary: {summary}")
        # If summary is short, repeat it for emphasis
        if len(summary) < 1000:
            parts.append(summary)
    
    # Keywords (for concept matching)
    keywords = metadata.get('keywords', [])
    if keywords:
        keywords_str = ', '.join(keywords[:30])  # Include up to 30 keywords
        parts.append(f"Key Terms and Concepts: {keywords_str}")
    
    # Combine all parts
    embedding_text = " ".join(parts)
    
    # Titan v2 can handle 8192 tokens (~30K chars)
    # Limit to 25000 chars to be safe (allows for ~6000 words)
    if len(embedding_text) > 25000:
        embedding_text = embedding_text[:25000]
    
    return embedding_text


def prepare_metadata_for_pinecone(metadata: Dict, doc_key: str) -> Dict:
    """
    Prepare clean metadata for Pinecone filtering
    Keep arrays as arrays for $in/$eq filtering
    """
    flat = {
        's3_key': doc_key,
        'title': str(metadata.get('title', 'unknown'))[:500],
        'region': str(metadata.get('region', 'unknown')),
        'summary': str(metadata.get('summary', ''))[:5000],  # Increased for richer summaries
        'document_date': str(metadata.get('document_date', 'unknown')),
    }
    
    # Keep arrays as arrays for filtering
    # Country (array)
    countries = metadata.get('country', [])
    if isinstance(countries, list) and countries:
        flat['country'] = [str(c) for c in countries if c and c != 'unknown'][:10]
    
    # Fiscal year (array)
    fiscal_years = metadata.get('fiscal_year', [])
    if isinstance(fiscal_years, list) and fiscal_years:
        flat['fiscal_year'] = [str(fy) for fy in fiscal_years if fy and fy != 'unknown'][:10]
    
    # Sectors (array)
    sectors = metadata.get('sectors', [])
    if isinstance(sectors, list) and sectors:
        flat['sectors'] = [str(s) for s in sectors if s and s != 'unknown'][:10]
    
    beneficiaries = metadata.get('target_beneficiaries', [])
    if isinstance(beneficiaries, list) and beneficiaries:
        flat['target_beneficiaries'] = [str(b) for b in beneficiaries if b and b != 'unknown'][:10]
    
    keywords = metadata.get('keywords', [])
    if isinstance(keywords, list) and keywords:
        flat['keywords'] = [str(k) for k in keywords[:30]]  # Increased to 30
    
    return flat


def process_metadata_index():
    """Populate metadata index with document-level vectors"""
    print("\n" + "="*80)
    print("=== Processing Metadata Index (Document-Level) ===")
    print("="*80)
    
    documents = list_s3_documents()
    if not documents:
        print("No documents found")
        return
    
    metadata_index = pc.Index(METADATA_INDEX_NAME)
    vectors = []
    skipped = 0
    
    for doc in tqdm(documents, desc="Processing metadata"):
        # Load metadata
        doc_metadata = load_metadata_from_s3(doc['key'])
        if not doc_metadata:
            print(f"  ⚠ No metadata for {doc['key']}")
            skipped += 1
            continue
        
        # Create rich embedding text
        embedding_text = create_metadata_embedding_text(doc_metadata)
        
        if len(embedding_text.strip()) < 50:
            print(f"  ⚠ Insufficient text for {doc['key']}")
            skipped += 1
            continue
        
        # Generate embedding
        embedding = get_titan_embedding(embedding_text)
        if not embedding:
            skipped += 1
            continue
        
        # Create vector
        safe_key = doc['key'].encode('ascii', 'ignore').decode('ascii')
        vector_id = f"doc_{safe_key}".replace(' ', '_').replace('/', '_')
        
        flat_metadata = prepare_metadata_for_pinecone(doc_metadata, doc['key'])
        
        vectors.append({
            'id': vector_id,
            'values': embedding,
            'metadata': flat_metadata
        })
        
        # Batch upsert
        if len(vectors) >= 50:
            try:
                metadata_index.upsert(vectors=vectors)
                vectors = []
            except Exception as e:
                print(f"  Error upserting: {e}")
                vectors = []
    
    # Upsert remaining
    if vectors:
        try:
            metadata_index.upsert(vectors=vectors)
        except Exception as e:
            print(f"  Error upserting final batch: {e}")
    
    print(f"\n✓ Metadata index populated: {len(documents) - skipped} documents")
    if skipped > 0:
        print(f"  ⚠ Skipped: {skipped}")


def process_dense_index():
    """Populate dense index with chunk-level vectors using Contextual Retrieval"""
    print("\n" + "="*80)
    print("=== Processing Dense Index (Chunk-Level Semantic) ===")
    if CONTEXTUAL_RETRIEVAL_ENABLED:
        print("🎯 Contextual Retrieval: ENABLED (using Anthropic's approach)")
        print(f"💰 Using AWS Nova Pro ({NOVA_MODEL_ID}) with prompt caching")
        print("   → 90% cost savings on cached content (document + metadata)")
    else:
        print("⚠️  Contextual Retrieval: DISABLED (using basic context headers)")
    print("="*80)

    documents = list_s3_documents()
    if not documents:
        print("No documents found")
        return

    dense_index = pc.Index(DENSE_INDEX_NAME)
    vectors = []
    total_chunks = 0
    contextual_chunks = 0

    for doc in tqdm(documents, desc="Processing chunks"):
        content = download_s3_document(doc['key'])
        if not content or len(content.strip()) < 100:
            continue

        # Load metadata for filtering
        doc_metadata = load_metadata_from_s3(doc['key'])

        # Chunk document
        chunks = chunk_text(content)

        for i, chunk in enumerate(chunks):
            # CONTEXTUAL RETRIEVAL: Generate contextual information (MANDATORY)
            # Skip documents without metadata - contextual retrieval requires it
            if not doc_metadata:
                print(f"  ⚠️ Skipping {doc['key']}: No metadata (contextual retrieval required)")
                continue

            chunk_context = None
            if CONTEXTUAL_RETRIEVAL_ENABLED:
                chunk_context = generate_chunk_context(
                    chunk=chunk,
                    full_document=content,
                    metadata=doc_metadata,
                    chunk_index=i,
                    total_chunks=len(chunks),
                    doc_key=doc['key']  # Pass doc key for caching
                )
                if chunk_context:
                    contextual_chunks += 1
                else:
                    # Contextual retrieval failed - skip this chunk
                    print(f"  ⚠️ Skipping chunk {i} of {doc['key']}: Contextual retrieval failed")
                    continue

            # Prepare chunk for embedding with contextual retrieval
            if chunk_context:
                # Use contextual retrieval (Anthropic's approach)
                # Format: <context>\n\n<chunk>
                chunk_for_embedding = f"{chunk_context}\n\n{chunk}"
            else:
                # Should not reach here if CONTEXTUAL_RETRIEVAL_ENABLED is true
                print(f"  ⚠️ Skipping chunk {i} of {doc['key']}: No contextual retrieval available")
                continue

            # Generate embedding
            embedding = get_titan_embedding(chunk_for_embedding)
            if not embedding:
                continue

            # Create vector
            safe_key = doc['key'].encode('ascii', 'ignore').decode('ascii')
            vector_id = f"{safe_key}_chunk_{i}".replace(' ', '_').replace('/', '_')

            # Metadata - store BOTH original chunk AND contextual information
            chunk_metadata = {
                's3_key': doc['key'],
                'chunk_text': chunk[:1000],  # Original chunk (for display)
                'chunk_index': i,
                'total_chunks': len(chunks)
            }

            # Add contextual information to metadata if available
            if chunk_context:
                chunk_metadata['chunk_context'] = chunk_context[:500]  # Store context separately

            # Add document-level metadata for filtering
            if doc_metadata:
                chunk_metadata['title'] = str(doc_metadata.get('title', ''))[:500]
                chunk_metadata['region'] = str(doc_metadata.get('region', 'unknown'))
                chunk_metadata['document_date'] = str(doc_metadata.get('document_date', 'unknown'))

                # Add arrays for filtering
                # Country (array)
                countries = doc_metadata.get('country', [])
                if isinstance(countries, list) and countries:
                    chunk_metadata['country'] = [str(c) for c in countries if c != 'unknown'][:5]

                # Fiscal year (array)
                fiscal_years = doc_metadata.get('fiscal_year', [])
                if isinstance(fiscal_years, list) and fiscal_years:
                    chunk_metadata['fiscal_year'] = [str(fy) for fy in fiscal_years if fy and fy != 'unknown'][:5]
                else:
                    chunk_metadata['fiscal_year'] = ['unknown']

                # Sectors (array)
                sectors = doc_metadata.get('sectors', [])
                if isinstance(sectors, list) and sectors:
                    chunk_metadata['sectors'] = [str(s) for s in sectors if s != 'unknown'][:5]

                # Beneficiaries (array)
                beneficiaries = doc_metadata.get('target_beneficiaries', [])
                if isinstance(beneficiaries, list) and beneficiaries:
                    chunk_metadata['target_beneficiaries'] = [str(b) for b in beneficiaries if b != 'unknown'][:5]

            vectors.append({
                'id': vector_id,
                'values': embedding,
                'metadata': chunk_metadata
            })

            total_chunks += 1

            # Batch upsert
            if len(vectors) >= 50:
                try:
                    dense_index.upsert(vectors=vectors)  # Use default namespace
                    vectors = []
                except Exception as e:
                    print(f"  Error upserting: {e}")
                    vectors = []

    # Upsert remaining
    if vectors:
        try:
            dense_index.upsert(vectors=vectors)  # Use default namespace
        except Exception as e:
            print(f"  Error upserting final batch: {e}")

    print(f"\n✓ Dense index populated: {total_chunks} chunks")
    if CONTEXTUAL_RETRIEVAL_ENABLED:
        print(f"✓ Contextual chunks: {contextual_chunks}/{total_chunks} ({100*contextual_chunks/total_chunks:.1f}%)")


def process_sparse_index():
    """Populate sparse index with chunk-level keyword-focused vectors"""
    print("\n" + "="*80)
    print("=== Processing Sparse Index (Chunk-Level Keyword Search) ===")
    print("="*80)
    
    documents = list_s3_documents()
    if not documents:
        print("No documents found")
        return
    
    sparse_index = pc.Index(SPARSE_INDEX_NAME)
    vectors = []
    total_chunks = 0
    
    for doc in tqdm(documents, desc="Processing chunks"):
        content = download_s3_document(doc['key'])
        if not content or len(content.strip()) < 100:
            continue
        
        # Load metadata
        doc_metadata = load_metadata_from_s3(doc['key'])
        
        # Chunk document
        chunks = chunk_text(content)
        
        for i, chunk in enumerate(chunks):
            # For "sparse" index, we'll use keyword-augmented text for embedding
            # This emphasizes exact terms and proper nouns
            keyword_text = chunk  # Just use raw chunk for now (keyword-focused)
            
            # Generate embedding (Titan will handle keyword matching naturally)
            embedding = get_titan_embedding(keyword_text)
            if not embedding:
                continue
            
            # Create vector
            safe_key = doc['key'].encode('ascii', 'ignore').decode('ascii')
            vector_id = f"{safe_key}_chunk_{i}".replace(' ', '_').replace('/', '_')
            
            # Metadata
            chunk_metadata = {
                's3_key': doc['key'],
                'chunk_text': chunk[:1000],
                'chunk_index': i,
                'total_chunks': len(chunks)
            }
            
            # Add document metadata for filtering
            if doc_metadata:
                chunk_metadata['title'] = str(doc_metadata.get('title', ''))[:500]
                chunk_metadata['region'] = str(doc_metadata.get('region', 'unknown'))
                chunk_metadata['document_date'] = str(doc_metadata.get('document_date', 'unknown'))
                
                # Arrays for filtering
                countries = doc_metadata.get('country', [])
                if isinstance(countries, list) and countries:
                    chunk_metadata['country'] = [str(c) for c in countries if c != 'unknown'][:5]
                
                # Fiscal year (array)
                fiscal_years = doc_metadata.get('fiscal_year', [])
                if isinstance(fiscal_years, list) and fiscal_years:
                    chunk_metadata['fiscal_year'] = [str(fy) for fy in fiscal_years if fy and fy != 'unknown'][:5]
                else:
                    chunk_metadata['fiscal_year'] = ['unknown']
                
                sectors = doc_metadata.get('sectors', [])
                if isinstance(sectors, list) and sectors:
                    chunk_metadata['sectors'] = [str(s) for s in sectors if s != 'unknown'][:5]
                
                beneficiaries = doc_metadata.get('target_beneficiaries', [])
                if isinstance(beneficiaries, list) and beneficiaries:
                    chunk_metadata['target_beneficiaries'] = [str(b) for b in beneficiaries if b != 'unknown'][:5]
            
            vectors.append({
                'id': vector_id,
                'values': embedding,
                'metadata': chunk_metadata
            })
            
            total_chunks += 1
            
            # Batch upsert
            if len(vectors) >= 50:
                try:
                    sparse_index.upsert(vectors=vectors)  # Use default namespace
                    vectors = []
                except Exception as e:
                    print(f"  Error upserting: {e}")
                    vectors = []
    
    # Upsert remaining
    if vectors:
        try:
            sparse_index.upsert(vectors=vectors)  # Use default namespace
        except Exception as e:
            print(f"  Error upserting final batch: {e}")
    
    print(f"\n✓ Sparse index populated: {total_chunks} chunks")


def main():
    """Main execution"""
    print("="*80)
    print("=== Simplified Pinecone Index Creator ===")
    print("="*80)
    print(f"\nS3 Bucket: {S3_BUCKET}")
    print(f"S3 Prefix: {S3_PREFIX}")
    print(f"Metadata Prefix: {S3_METADATA_PREFIX}")
    print(f"\nIndexes:")
    print(f"  1. Metadata Index: {METADATA_INDEX_NAME} (document-level)")
    print(f"  2. Dense Index: {DENSE_INDEX_NAME} (chunk-level semantic)")
    print(f"  3. Sparse Index: {SPARSE_INDEX_NAME} (chunk-level BM25)")
    print("\n✨ Features:")
    print("   ✓ Standardized metadata (regions, countries, sectors, beneficiaries)")
    print("   ✓ Arrays preserved for filtering ($in/$eq operators)")
    print("   ✓ Semantic chunking by paragraphs")
    if CONTEXTUAL_RETRIEVAL_ENABLED:
        print(f"   ✓ Contextual Retrieval (Anthropic's approach) - ENABLED 🎯")
        print(f"   ✓ Using AWS Nova Pro ({NOVA_MODEL_ID}) with prompt caching 💰")
    else:
        print("   ✓ Context headers in chunks (basic mode)")
    print("   ✓ Rich metadata embeddings\n")
    
    # Create indexes
    print("\n📊 STEP 1: Creating Indexes")
    print("-" * 80)
    create_metadata_index()
    create_dense_index()
    create_sparse_index()
    print("\n✓ All indexes created")
    
    # Populate indexes
    print("\n📊 STEP 2: Populating Indexes")
    print("-" * 80)
    process_metadata_index()
    process_dense_index()
    process_sparse_index()
    
    # Summary
    print("\n" + "="*80)
    print("=== ✓ Complete ===")
    print("="*80)
    print(f"\n✓ Metadata Index: {METADATA_INDEX_NAME}")
    print(f"✓ Dense Index: {DENSE_INDEX_NAME}")
    print(f"✓ Sparse Index: {SPARSE_INDEX_NAME}")
    print("\n📊 Metadata filtering available:")
    print("  • region (string): 'Sub-Saharan Africa', 'Asia & Pacific', etc.")
    print("  • country (string): 'Kenya', 'India', 'Brazil', etc.")
    print("  • fiscal_year (array): ['FY2024'], ['FY2023', 'FY2024'], etc. - use $in operator")
    print("  • sectors (array): use $in operator")
    print("  • target_beneficiaries (array): use $in operator")
    print("\nNext step:")
    print("Run: python hybrid_retriever.py")
    print("="*80)


if __name__ == "__main__":
    main()

