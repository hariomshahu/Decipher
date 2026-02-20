"""
FAR Contextual Index Builder

Creates Pinecone index with contextual embeddings using Anthropic's approach:
1. For each section, generate context using LLM
2. Prepend context to section text
3. Embed the contextual text
4. Store in Pinecone with rich metadata
"""

import os
import json
import time
import boto3
from typing import Dict, List, Optional
from pinecone import Pinecone, ServerlessSpec
from .models import FARSection, FAR_PART_TITLES
from .parser import FARParser


class FARContextualIndexer:
    """Build Pinecone index with contextual embeddings"""
    
    def __init__(self, index_name: str = "far-hybrid-index"):
        self.index_name = index_name
        
        # Initialize Pinecone
        self.pc = Pinecone(api_key=os.getenv('PINECONE_API_KEY'))
        
        # Initialize Bedrock
        self.bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
        
        # Model IDs
        region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
        self.nova_model = f"{region_prefix}.amazon.nova-pro-v1:0"
        self.embed_model = "amazon.titan-embed-text-v2:0"
        
        self.index = None
        
        # Cache stats
        self.cache_stats = {
            'cache_read_tokens': 0,
            'cache_write_tokens': 0,
            'total_sections': 0
        }
    
    def create_index(self, dimension: int = 1024):
        """Create Pinecone index"""
        
        print(f"\n🔧 Creating Pinecone index: {self.index_name}")
        
        existing = [idx.name for idx in self.pc.list_indexes()]
        
        if self.index_name in existing:
            print(f"   Index exists, deleting...")
            self.pc.delete_index(self.index_name)
            time.sleep(5)
        
        self.pc.create_index(
            name=self.index_name,
            dimension=dimension,
            metric='cosine',
            spec=ServerlessSpec(cloud='aws', region='us-east-1')
        )
        
        # Wait for ready
        print("   Waiting for index to be ready...", end="", flush=True)
        for _ in range(60):
            time.sleep(1)
            print(".", end="", flush=True)
            try:
                desc = self.pc.describe_index(self.index_name)
                if desc.status.ready:
                    break
            except:
                pass
        print()
        
        self.index = self.pc.Index(self.index_name)
        print(f"   ✅ Index ready")
    
    def generate_embedding(self, text: str) -> List[float]:
        """Generate embedding using AWS Titan"""
        try:
            response = self.bedrock.invoke_model(
                modelId=self.embed_model,
                body=json.dumps({"inputText": text[:8000]}),
                contentType='application/json',
                accept='application/json'
            )
            result = json.loads(response['body'].read())
            return result['embedding']
        except Exception as e:
            print(f"Embedding error: {e}")
            return [0.0] * 1024
    
    def generate_context(self, section: FARSection, part_context: str = None) -> str:
        """
        Generate contextual prefix for a section using LLM.
        
        This is Anthropic's Contextual Retrieval approach:
        - Prepend situating context to improve retrieval
        - Use prompt caching for efficiency
        """
        
        try:
            # Build document context (cacheable)
            doc_context = f"""FAR (Federal Acquisition Regulation) Reference:
Part {section.part}: {section.part_title}
Subpart {section.subpart}: {section.subpart_title or 'N/A'}

This document contains federal acquisition regulations for government contracting."""

            # Add part-specific context if provided
            if part_context:
                doc_context += f"\n\n{part_context}"
            
            # Section-specific instruction (not cached)
            instruction = f"""Generate a brief (2-3 sentence) context for this FAR section that explains:
1. What this section covers
2. When a contractor would need to reference it

Section: {section.citation} - {section.title}

Content:
{section.full_text[:2000]}

Context:"""

            # Call Nova with prompt caching
            response = self.bedrock.converse(
                modelId=self.nova_model,
                messages=[{
                    "role": "user",
                    "content": [
                        {"text": doc_context},
                        {"cachePoint": {"type": "default"}},  # Cache checkpoint
                        {"text": instruction}
                    ]
                }],
                inferenceConfig={"maxTokens": 150, "temperature": 0.2}
            )
            
            # Track cache stats
            usage = response.get('usage', {})
            self.cache_stats['cache_read_tokens'] += usage.get('cacheReadInputTokenCount', 0)
            self.cache_stats['cache_write_tokens'] += usage.get('cacheWriteInputTokenCount', 0)
            
            context = response['output']['message']['content'][0]['text'].strip()
            
            return context
            
        except Exception as e:
            print(f"   ⚠️ Context generation error: {e}")
            # Fallback: simple context
            return f"FAR {section.section_number} - {section.title}. Part of FAR Part {section.part}: {section.part_title}."
    
    def index_sections(self, sections: Dict[str, FARSection], batch_size: int = 50):
        """Index all sections with contextual embeddings"""
        
        print(f"\n📊 Indexing {len(sections)} sections with contextual retrieval...")
        
        if not self.index:
            self.create_index()
        
        # Group sections by part for context caching
        parts_sections: Dict[int, List[FARSection]] = {}
        for section in sections.values():
            if section.part not in parts_sections:
                parts_sections[section.part] = []
            parts_sections[section.part].append(section)
        
        vectors = []
        indexed = 0
        
        for part_num in sorted(parts_sections.keys()):
            part_sections = parts_sections[part_num]
            part_title = FAR_PART_TITLES.get(part_num, f"Part {part_num}")
            
            print(f"\n   Part {part_num}: {part_title} ({len(part_sections)} sections)")
            
            # Generate part context (will be cached)
            part_context = f"Part {part_num} - {part_title}"
            
            for section in part_sections:
                try:
                    # Generate contextual prefix
                    context = self.generate_context(section, part_context)
                    
                    # Build contextual text for embedding
                    contextual_text = f"{context}\n\n---\n\n{section.full_text}"
                    
                    # Generate embedding
                    embedding = self.generate_embedding(contextual_text)
                    
                    # Build vector
                    vector = {
                        "id": section.id,
                        "values": embedding,
                        "metadata": {
                            "section_number": section.section_number,
                            "citation": section.citation,
                            "title": section.title,
                            "part": section.part,
                            "part_title": section.part_title,
                            "subpart": section.subpart or "",
                            "text": section.full_text[:30000],
                            "context": context,
                            "url": section.official_url,
                            "keywords": section.keywords[:10]
                        }
                    }
                    vectors.append(vector)
                    
                    # Batch upsert
                    if len(vectors) >= batch_size:
                        self.index.upsert(vectors=vectors)
                        indexed += len(vectors)
                        vectors = []
                        print(f"      Progress: {indexed}/{len(sections)}")
                        time.sleep(0.3)
                    
                except Exception as e:
                    print(f"      ⚠️ Error indexing {section.section_number}: {e}")
                
                self.cache_stats['total_sections'] += 1
        
        # Final batch
        if vectors:
            self.index.upsert(vectors=vectors)
            indexed += len(vectors)
        
        print(f"\n   ✅ Indexed {indexed} sections")
        print(f"\n   📊 Cache Statistics:")
        print(f"      Cache read tokens:  {self.cache_stats['cache_read_tokens']:,}")
        print(f"      Cache write tokens: {self.cache_stats['cache_write_tokens']:,}")
        
        return indexed
    
    def verify_index(self):
        """Verify the index with test queries"""
        
        print("\n🧪 Verifying index...")
        
        test_queries = [
            ("What is FAR 2.201?", "2.201"),
            ("cost allowability entertainment", "31.205"),
            ("small business subcontracting", "19"),
            ("termination for convenience", "49"),
        ]
        
        for query, expected in test_queries:
            embedding = self.generate_embedding(query)
            results = self.index.query(vector=embedding, top_k=3, include_metadata=True)
            
            if results.matches:
                top_section = results.matches[0].metadata.get('section_number', '')
                score = results.matches[0].score
                match = "✅" if expected in top_section else "⚠️"
                print(f"   {match} '{query[:30]}...' → {top_section} (score: {score:.3f})")
            else:
                print(f"   ❌ '{query[:30]}...' → No results")


def build_far_index(chunks_file: str = "far_chunks.json",
                    s3_bucket: str = None,
                    s3_prefix: str = "far_v2/",
                    index_name: str = "far-hybrid-index"):
    """
    Complete FAR index building process:
    1. Parse chunks into structured sections
    2. Upload to S3
    3. Build Pinecone index with contextual embeddings
    """
    
    from .parser import FARParser
    from .storage import FARS3Storage
    
    print("=" * 60)
    print("🚀 FAR Hybrid Index Builder")
    print("=" * 60)
    
    # 1. Parse chunks
    print("\n📖 Step 1: Parse FAR chunks")
    parser = FARParser()
    sections = parser.parse_chunks_file(chunks_file)
    parser.build_cross_references()
    parser.build_hierarchy()
    
    # 2. Upload to S3
    if s3_bucket:
        print("\n☁️  Step 2: Upload to S3")
        bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
        storage = FARS3Storage(s3_bucket, s3_prefix)
        storage.upload_all(sections, bedrock)
    
    # 3. Build Pinecone index
    print("\n🔍 Step 3: Build Pinecone index with contextual embeddings")
    indexer = FARContextualIndexer(index_name)
    indexer.create_index()
    indexer.index_sections(sections)
    indexer.verify_index()
    
    print("\n" + "=" * 60)
    print("✅ FAR Hybrid Index Complete!")
    print("=" * 60)
    
    return {
        'sections': len(sections),
        's3_bucket': s3_bucket,
        's3_prefix': s3_prefix,
        'index_name': index_name
    }


if __name__ == "__main__":
    import argparse
    
    arg_parser = argparse.ArgumentParser(description='Build FAR Hybrid Index')
    arg_parser.add_argument('--chunks-file', default='far_chunks.json')
    arg_parser.add_argument('--s3-bucket', default='usaid-processed-files')
    arg_parser.add_argument('--s3-prefix', default='far_v2/')
    arg_parser.add_argument('--index-name', default='far-hybrid-index')
    
    args = arg_parser.parse_args()
    
    build_far_index(
        chunks_file=args.chunks_file,
        s3_bucket=args.s3_bucket,
        s3_prefix=args.s3_prefix,
        index_name=args.index_name
    )




