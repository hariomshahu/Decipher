#!/usr/bin/env python3
"""
FAR Index Builder

Creates and populates Pinecone indexes for FAR compliance documents:
1. Generates contextual embeddings using Anthropic's Contextual Retrieval approach
2. Creates Pinecone indexes (dense for semantic search)
3. Upserts chunks with rich metadata

Contextual Retrieval:
- Uses AWS Nova Pro to generate context for each chunk
- Prepends context to chunk before embedding
- Significantly improves retrieval accuracy (49% reduction in failed retrievals per Anthropic)

Usage:
    python far_index_builder.py --create-index  # Create new index
    python far_index_builder.py --index         # Index processed chunks
    python far_index_builder.py --all           # Process, create, and index
"""

import os
import json
import time
import boto3
from typing import List, Dict, Optional, Tuple
from pinecone import Pinecone, ServerlessSpec
from dotenv import load_dotenv
from far_document_processor import FARDocumentProcessor, FARChunk

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')

# FAR-specific index name
FAR_INDEX_NAME = os.getenv('FAR_INDEX_NAME', 'far-compliance-index')

# Embedding configuration
EMBEDDING_MODEL = 'amazon.titan-embed-text-v2:0'
EMBEDDING_DIMENSION = 1024

# Contextual Retrieval Configuration (Anthropic's approach)
CONTEXTUAL_RETRIEVAL_ENABLED = os.getenv('FAR_CONTEXTUAL_RETRIEVAL', 'true').lower() == 'true'

# AWS Nova configuration for contextual retrieval
region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'us'
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', f'{region_prefix}.amazon.nova-pro-v1:0')

# Batch settings
BATCH_SIZE = 50
RATE_LIMIT_DELAY = 0.5  # seconds between batches


class FARIndexBuilder:
    """Build and manage FAR compliance Pinecone index"""
    
    def __init__(self):
        self.pc = Pinecone(api_key=PINECONE_API_KEY)
        self.bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)
        self.index = None
        
    def create_index(self, index_name: str = FAR_INDEX_NAME) -> bool:
        """Create a new Pinecone index for FAR documents"""
        print(f"\n🔧 Creating Pinecone index: {index_name}")
        
        # Check if index already exists
        existing_indexes = [idx.name for idx in self.pc.list_indexes()]
        
        if index_name in existing_indexes:
            print(f"   Index '{index_name}' already exists")
            user_input = input("   Delete and recreate? (y/n): ").strip().lower()
            if user_input == 'y':
                print(f"   Deleting existing index...")
                self.pc.delete_index(index_name)
                time.sleep(5)  # Wait for deletion
            else:
                print("   Using existing index")
                self.index = self.pc.Index(index_name)
                return True
        
        # Create new index
        try:
            self.pc.create_index(
                name=index_name,
                dimension=EMBEDDING_DIMENSION,
                metric='cosine',
                spec=ServerlessSpec(
                    cloud='aws',
                    region='us-east-1'
                )
            )
            
            # Wait for index to be ready
            print("   Waiting for index to be ready...")
            while not self.pc.describe_index(index_name).status['ready']:
                time.sleep(2)
            
            self.index = self.pc.Index(index_name)
            print(f"✅ Index '{index_name}' created successfully")
            return True
            
        except Exception as e:
            print(f"❌ Error creating index: {e}")
            return False
    
    def connect_to_index(self, index_name: str = FAR_INDEX_NAME) -> bool:
        """Connect to existing Pinecone index"""
        try:
            self.index = self.pc.Index(index_name)
            stats = self.index.describe_index_stats()
            print(f"✅ Connected to index '{index_name}'")
            print(f"   Total vectors: {stats.total_vector_count}")
            return True
        except Exception as e:
            print(f"❌ Error connecting to index: {e}")
            return False
    
    def generate_embedding(self, text: str) -> Optional[List[float]]:
        """Generate embedding using AWS Titan"""
        try:
            body = json.dumps({
                "inputText": text[:8000],  # Titan limit
                "dimensions": EMBEDDING_DIMENSION,
                "normalize": True
            })
            
            response = self.bedrock_runtime.invoke_model(
                modelId=EMBEDDING_MODEL,
                contentType='application/json',
                accept='application/json',
                body=body
            )
            
            response_body = json.loads(response['body'].read())
            return response_body['embedding']
            
        except Exception as e:
            print(f"   ❌ Embedding error: {e}")
            return None
    
    def generate_contextual_chunk(self, chunk: FARChunk, document_context: str) -> Tuple[str, bool, Dict]:
        """
        Generate contextual version of chunk using Anthropic's Contextual Retrieval approach
        with AWS Bedrock prompt caching for cost savings.
        
        Prompt Caching Strategy:
        - Document context is placed BEFORE the cachePoint (reused across all chunks)
        - Chunk-specific instruction is placed AFTER the cachePoint (unique per chunk)
        - Cache TTL: 5 minutes, resets on each hit
        - Minimum 1024 tokens required for Nova model caching
        - First chunk: Writes to cache at standard rate
        - Subsequent chunks: Reads from cache at reduced rate (~90% savings)
        
        Returns:
            Tuple of (contextual_chunk_text, success_bool, cache_stats_dict)
        """
        cache_stats = {
            'cache_read_tokens': 0,
            'cache_write_tokens': 0,
            'input_tokens': 0,
            'output_tokens': 0
        }
        
        if not CONTEXTUAL_RETRIEVAL_ENABLED:
            return chunk.text, False, cache_stats
        
        try:
            # Build FAR-specific context document (this gets CACHED)
            # Must be large enough for caching (1024+ tokens for Nova)
            document_block = f"""<document>
{document_context[:6000]}
</document>

FAR Document Structure:
- Part: {chunk.part}
- Subpart: {chunk.subpart or 'N/A'}
- Section: {chunk.section or 'N/A'}
- Title: {chunk.title}
- Type: {chunk.clause_type or 'regulation'}
- Source: {chunk.source_file}

This document is part of the Federal Acquisition Regulation (FAR), which governs the 
acquisition process for the U.S. federal government. The FAR provides uniform policies 
and procedures for acquisition by all executive agencies."""

            # Chunk-specific instruction (NOT cached - changes for each chunk)
            chunk_instruction = f"""Here is the chunk we want to situate within the FAR document:
<chunk>
{chunk.text[:1000]}
</chunk>

This is from the Federal Acquisition Regulation (FAR). Please give a short succinct context (2-3 sentences) to situate this chunk within the FAR structure and its regulatory purpose. 

Include:
- Which FAR Part/Section this belongs to
- What compliance area it addresses
- Why this regulation matters for government contractors

Answer only with the succinct context and nothing else."""

            # Build messages for Converse API with EXPLICIT prompt caching
            # Following AWS Bedrock prompt caching guide:
            # https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html
            messages = [
                {
                    "role": "user",
                    "content": [
                        # Cacheable content: document text (reused across all chunks from same doc)
                        {"text": document_block},
                        # Cache checkpoint after document (for Nova models)
                        {"cachePoint": {"type": "default"}},
                        # New content for each chunk (NOT cached)
                        {"text": chunk_instruction}
                    ]
                }
            ]
            
            # Call Nova Pro with prompt caching
            response = self.bedrock_runtime.converse(
                modelId=NOVA_MODEL_ID,
                messages=messages,
                inferenceConfig={
                    "maxTokens": 150,  # Anthropic recommends 50-100 tokens
                    "temperature": 0.2
                }
            )
            
            # Extract cache statistics from response
            usage = response.get('usage', {})
            cache_stats = {
                'cache_read_tokens': usage.get('cacheReadInputTokenCount', 0),
                'cache_write_tokens': usage.get('cacheWriteInputTokenCount', 0),
                'input_tokens': usage.get('inputTokens', 0),
                'output_tokens': usage.get('outputTokens', 0)
            }
            
            # Extract contextual summary
            context_summary = response['output']['message']['content'][0]['text'].strip()
            
            # Prepend context to chunk (Anthropic's approach)
            contextual_chunk = f"{context_summary}\n\n---\n\n{chunk.text}"
            
            return contextual_chunk, True, cache_stats
            
        except Exception as e:
            print(f"      ⚠️ Contextual retrieval failed: {e}")
            # Fallback: prepend basic FAR context header
            basic_context = f"[FAR {chunk.part}] [{chunk.section or 'General'}] {chunk.title}"
            fallback_chunk = f"{basic_context}\n\n{chunk.text}"
            return fallback_chunk, False, cache_stats
    
    def prepare_vector(self, chunk: FARChunk, embedding: List[float], 
                        contextual_text: str = None) -> Dict:
        """
        Prepare a chunk for Pinecone upsert with contextual retrieval metadata.
        
        Stores both original chunk text and contextual text for:
        - Original: Display to users
        - Contextual: What was actually embedded (for debugging/transparency)
        """
        
        # Build rich metadata for filtering and display
        metadata = {
            'text': chunk.text[:8000],  # Original chunk text (for display)
            'part': chunk.part,
            'title': chunk.title,
            'source_file': chunk.source_file,
            'clause_type': chunk.clause_type or 'regulation',
            'page_start': chunk.page_start,
            'page_end': chunk.page_end,
            'chunk_index': chunk.chunk_index,
            'total_chunks': chunk.total_chunks,
        }
        
        # Add contextual text if provided (what was actually embedded)
        if contextual_text and contextual_text != chunk.text:
            # Store the context portion only (first part before the divider)
            if "\n\n---\n\n" in contextual_text:
                context_part = contextual_text.split("\n\n---\n\n")[0]
                metadata['chunk_context'] = context_part[:1000]  # Limit context size
        
        # Add optional fields
        if chunk.subpart:
            metadata['subpart'] = chunk.subpart
        if chunk.section:
            metadata['section'] = chunk.section
        if chunk.keywords:
            metadata['keywords'] = chunk.keywords[:10]  # Limit keywords
        
        return {
            'id': chunk.chunk_id,
            'values': embedding,
            'metadata': metadata
        }
    
    def index_chunks(self, chunks: List[FARChunk], full_document_text: str = None) -> Dict:
        """
        Index all chunks to Pinecone using Contextual Retrieval with Prompt Caching.
        
        Uses Anthropic's contextual retrieval approach with AWS Bedrock prompt caching:
        1. For each chunk, generate a contextual summary using Nova Pro
        2. Document context is cached (reused across all chunks from same doc)
        3. Prepend the context to the chunk
        4. Generate embedding from the contextual chunk
        5. Store both original and contextual text in metadata
        
        Prompt caching saves ~90% on tokens for chunks 2+ from same document.
        """
        if not self.index:
            raise ValueError("No index connected. Call create_index() or connect_to_index() first")
        
        print(f"\n📤 Indexing {len(chunks)} chunks to Pinecone...")
        if CONTEXTUAL_RETRIEVAL_ENABLED:
            print("🎯 Contextual Retrieval: ENABLED (Anthropic's approach)")
            print("💰 Prompt Caching: ENABLED (AWS Bedrock)")
        else:
            print("⚠️  Contextual Retrieval: DISABLED (basic headers only)")
        print("=" * 60)
        
        stats = {
            'total': len(chunks),
            'indexed': 0,
            'failed': 0,
            'contextual_success': 0,
            'contextual_fallback': 0,
            'batches': 0,
            # Cache statistics
            'cache_read_tokens': 0,
            'cache_write_tokens': 0,
            'total_input_tokens': 0,
            'total_output_tokens': 0
        }
        
        # Build document context for contextual retrieval
        # Group chunks by source file and build context
        document_contexts = {}
        for chunk in chunks:
            if chunk.source_file not in document_contexts:
                # Build context from chunks of this document
                doc_chunks = [c for c in chunks if c.source_file == chunk.source_file]
                # Take first ~6000 chars as document context
                context_text = "\n\n".join([c.text[:500] for c in doc_chunks[:20]])
                document_contexts[chunk.source_file] = context_text[:6000]
        
        # Track chunks per document for cache efficiency reporting
        chunks_per_doc = {}
        for chunk in chunks:
            chunks_per_doc[chunk.source_file] = chunks_per_doc.get(chunk.source_file, 0) + 1
        
        print(f"\n   Documents: {len(document_contexts)}")
        print(f"   Avg chunks/doc: {len(chunks) / len(document_contexts):.1f}")
        
        # Process in batches
        for i in range(0, len(chunks), BATCH_SIZE):
            batch = chunks[i:i + BATCH_SIZE]
            batch_num = (i // BATCH_SIZE) + 1
            total_batches = (len(chunks) + BATCH_SIZE - 1) // BATCH_SIZE
            
            print(f"\n   Batch {batch_num}/{total_batches} ({len(batch)} chunks)")
            
            vectors = []
            batch_cache_reads = 0
            batch_cache_writes = 0
            
            for chunk in batch:
                # Get document context
                doc_context = document_contexts.get(chunk.source_file, "")
                
                # Generate contextual chunk with cache stats
                contextual_text, is_contextual, cache_stats = self.generate_contextual_chunk(chunk, doc_context)
                
                # Track cache statistics
                stats['cache_read_tokens'] += cache_stats.get('cache_read_tokens', 0)
                stats['cache_write_tokens'] += cache_stats.get('cache_write_tokens', 0)
                stats['total_input_tokens'] += cache_stats.get('input_tokens', 0)
                stats['total_output_tokens'] += cache_stats.get('output_tokens', 0)
                batch_cache_reads += cache_stats.get('cache_read_tokens', 0)
                batch_cache_writes += cache_stats.get('cache_write_tokens', 0)
                
                if is_contextual:
                    stats['contextual_success'] += 1
                else:
                    stats['contextual_fallback'] += 1
                
                # Generate embedding from contextual chunk
                embedding = self.generate_embedding(contextual_text)
                if embedding:
                    # Prepare vector with both original and contextual text
                    vector = self.prepare_vector(chunk, embedding, contextual_text)
                    vectors.append(vector)
                    stats['indexed'] += 1
                else:
                    stats['failed'] += 1
            
            # Upsert batch
            if vectors:
                try:
                    self.index.upsert(vectors=vectors, namespace="default")
                    stats['batches'] += 1
                    contextual_pct = (stats['contextual_success'] / (stats['indexed'] or 1)) * 100
                    cache_info = f"cache: {batch_cache_reads} read, {batch_cache_writes} write" if CONTEXTUAL_RETRIEVAL_ENABLED else ""
                    print(f"      ✓ Upserted {len(vectors)} vectors (contextual: {contextual_pct:.0f}%) {cache_info}")
                except Exception as e:
                    print(f"      ✗ Upsert error: {e}")
                    stats['failed'] += len(vectors)
                    stats['indexed'] -= len(vectors)
            
            # Rate limiting
            time.sleep(RATE_LIMIT_DELAY)
        
        print("\n" + "=" * 60)
        print(f"✅ Indexing complete!")
        print(f"   Total: {stats['total']}")
        print(f"   Indexed: {stats['indexed']}")
        print(f"   Failed: {stats['failed']}")
        
        if CONTEXTUAL_RETRIEVAL_ENABLED:
            print(f"\n   📊 Contextual Retrieval Stats:")
            print(f"      Success: {stats['contextual_success']}")
            print(f"      Fallback: {stats['contextual_fallback']}")
            
            print(f"\n   💰 Prompt Caching Stats:")
            print(f"      Cache Read Tokens: {stats['cache_read_tokens']:,}")
            print(f"      Cache Write Tokens: {stats['cache_write_tokens']:,}")
            print(f"      Total Input Tokens: {stats['total_input_tokens']:,}")
            print(f"      Total Output Tokens: {stats['total_output_tokens']:,}")
            
            # Calculate savings
            if stats['cache_read_tokens'] > 0:
                # Cache reads cost ~10% of regular tokens
                saved_tokens = stats['cache_read_tokens'] * 0.9
                savings_pct = (saved_tokens / (stats['total_input_tokens'] or 1)) * 100
                print(f"      Estimated Savings: ~{savings_pct:.1f}% ({saved_tokens:,.0f} tokens)")
        
        return stats
    
    def search(self, query: str, top_k: int = 10, filters: Dict = None) -> List[Dict]:
        """Search the FAR index"""
        if not self.index:
            raise ValueError("No index connected")
        
        # Generate query embedding
        query_embedding = self.generate_embedding(query)
        if not query_embedding:
            return []
        
        # Build filter
        pinecone_filter = None
        if filters:
            filter_clauses = []
            if filters.get('part'):
                filter_clauses.append({'part': {'$eq': filters['part']}})
            if filters.get('clause_type'):
                filter_clauses.append({'clause_type': {'$eq': filters['clause_type']}})
            if filters.get('section'):
                filter_clauses.append({'section': {'$eq': filters['section']}})
            
            if len(filter_clauses) == 1:
                pinecone_filter = filter_clauses[0]
            elif len(filter_clauses) > 1:
                pinecone_filter = {'$and': filter_clauses}
        
        # Search (no namespace - use default empty namespace)
        results = self.index.query(
            vector=query_embedding,
            filter=pinecone_filter,
            top_k=top_k,
            include_metadata=True
        )
        
        return [
            {
                'id': match['id'],
                'score': match['score'],
                'metadata': match['metadata']
            }
            for match in results['matches']
        ]
    
    def get_index_stats(self) -> Dict:
        """Get index statistics"""
        if not self.index:
            return {}
        
        stats = self.index.describe_index_stats()
        return {
            'total_vectors': stats.total_vector_count,
            'dimension': stats.dimension,
            'namespaces': dict(stats.namespaces) if stats.namespaces else {}
        }


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Build FAR compliance Pinecone index')
    parser.add_argument('--create-index', action='store_true', help='Create new Pinecone index')
    parser.add_argument('--index', action='store_true', help='Index processed chunks')
    parser.add_argument('--all', action='store_true', help='Process documents, create index, and index chunks')
    parser.add_argument('--search', type=str, help='Test search query')
    parser.add_argument('--source-dir', type=str, help='Source directory for FAR PDFs')
    parser.add_argument('--chunks-file', type=str, help='Pre-processed chunks JSON file')
    
    args = parser.parse_args()
    
    builder = FARIndexBuilder()
    
    if args.all:
        # Full pipeline: process -> create -> index
        print("\n🚀 Running full FAR indexing pipeline...")
        
        # Step 1: Process documents
        processor = FARDocumentProcessor(source_dir=args.source_dir)
        chunks = processor.process_all_documents()
        
        if not chunks:
            print("❌ No chunks generated. Exiting.")
            return
        
        # Save chunks
        chunks_file = processor.export_chunks()
        
        # Step 2: Create index
        if not builder.create_index():
            print("❌ Failed to create index. Exiting.")
            return
        
        # Step 3: Index chunks
        builder.index_chunks(chunks)
        
        print("\n🎉 FAR indexing pipeline complete!")
        print(f"   Index: {FAR_INDEX_NAME}")
        print(f"   Stats: {builder.get_index_stats()}")
        
    elif args.create_index:
        builder.create_index()
        
    elif args.index:
        # Load chunks and index
        if args.chunks_file and os.path.exists(args.chunks_file):
            with open(args.chunks_file) as f:
                chunks_data = json.load(f)
            chunks = [FARChunk(**c) for c in chunks_data]
        else:
            # Process documents first
            processor = FARDocumentProcessor(source_dir=args.source_dir)
            chunks = processor.process_all_documents()
        
        if chunks:
            builder.connect_to_index()
            builder.index_chunks(chunks)
            
    elif args.search:
        builder.connect_to_index()
        results = builder.search(args.search, top_k=5)
        
        print(f"\n🔍 Search: '{args.search}'")
        print("=" * 60)
        for i, r in enumerate(results, 1):
            print(f"\n{i}. Score: {r['score']:.4f}")
            print(f"   Part: {r['metadata'].get('part', 'N/A')}")
            print(f"   Section: {r['metadata'].get('section', 'N/A')}")
            print(f"   Title: {r['metadata'].get('title', 'N/A')[:80]}")
            print(f"   Type: {r['metadata'].get('clause_type', 'N/A')}")
            print(f"   Preview: {r['metadata'].get('text', '')[:200]}...")
    
    else:
        parser.print_help()


if __name__ == "__main__":
    main()






