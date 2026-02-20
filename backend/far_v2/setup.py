#!/usr/bin/env python3
"""
FAR v2 Setup Script

Complete setup for the hybrid FAR agent:
1. Parse existing chunks into structured sections
2. Upload structured data to S3
3. Build Pinecone index with contextual embeddings
4. Verify the setup
"""

import os
import sys
import argparse

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()


def main():
    parser = argparse.ArgumentParser(description='Setup FAR v2 Hybrid Agent')
    parser.add_argument('--chunks-file', default='far_chunks.json',
                       help='Input chunks file (default: far_chunks.json)')
    parser.add_argument('--s3-bucket', default=os.getenv('S3_BUCKET', 'usaid-processed-files'),
                       help='S3 bucket for storage')
    parser.add_argument('--s3-prefix', default='far_v2/',
                       help='S3 prefix (default: far_v2/)')
    parser.add_argument('--index-name', default='far-hybrid-index',
                       help='Pinecone index name')
    parser.add_argument('--skip-s3', action='store_true',
                       help='Skip S3 upload (just build index)')
    parser.add_argument('--skip-index', action='store_true',
                       help='Skip Pinecone indexing (just upload to S3)')
    
    args = parser.parse_args()
    
    print("=" * 70)
    print("🚀 FAR v2 HYBRID AGENT SETUP")
    print("=" * 70)
    print(f"   Chunks file:  {args.chunks_file}")
    print(f"   S3 bucket:    {args.s3_bucket}")
    print(f"   S3 prefix:    {args.s3_prefix}")
    print(f"   Index name:   {args.index_name}")
    print("=" * 70)
    
    # Change to backend directory
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(backend_dir)
    
    # Import modules
    from far_v2.parser import FARParser
    from far_v2.storage import FARS3Storage
    from far_v2.indexer import FARContextualIndexer
    import boto3
    
    # Step 1: Parse chunks
    print("\n" + "=" * 60)
    print("📖 STEP 1: Parse FAR chunks into structured sections")
    print("=" * 60)
    
    parser = FARParser()
    sections = parser.parse_chunks_file(args.chunks_file)
    parser.build_cross_references()
    parser.build_hierarchy()
    
    print(f"\n   Total sections: {len(sections)}")
    
    # Step 2: Upload to S3
    if not args.skip_s3:
        print("\n" + "=" * 60)
        print("☁️  STEP 2: Upload to S3")
        print("=" * 60)
        
        bedrock = boto3.client('bedrock-runtime', region_name=os.getenv('AWS_REGION', 'us-east-1'))
        storage = FARS3Storage(args.s3_bucket, args.s3_prefix)
        storage.upload_all(sections, bedrock)
    else:
        print("\n⏭️  Skipping S3 upload")
    
    # Step 3: Build Pinecone index
    if not args.skip_index:
        print("\n" + "=" * 60)
        print("🔍 STEP 3: Build Pinecone index with contextual embeddings")
        print("=" * 60)
        
        indexer = FARContextualIndexer(args.index_name)
        indexer.create_index()
        indexer.index_sections(sections)
        indexer.verify_index()
    else:
        print("\n⏭️  Skipping Pinecone indexing")
    
    # Step 4: Verify
    print("\n" + "=" * 60)
    print("✅ STEP 4: Verification")
    print("=" * 60)
    
    if not args.skip_s3:
        from far_v2.retrieval import FARHybridRetrieval
        
        retrieval = FARHybridRetrieval(
            s3_bucket=args.s3_bucket,
            s3_prefix=args.s3_prefix,
            pinecone_index_name=args.index_name
        )
        
        # Test queries
        test_queries = [
            "What is FAR 2.201?",
            "tell me about part 31",
            "can I charge entertainment costs?",
            "small business requirements"
        ]
        
        print("\n   Testing hybrid retrieval:")
        for query in test_queries:
            result = retrieval.retrieve(query)
            method = result['method']
            count = len(result['results'])
            print(f"   ✅ '{query[:30]}...' → {method} ({count} results)")
    
    print("\n" + "=" * 70)
    print("🎉 FAR v2 SETUP COMPLETE!")
    print("=" * 70)
    print(f"""
Next steps:
1. Start the backend server:
   python app.py

2. Test the new endpoints:
   - GET  /api/far/v2/health
   - POST /api/far/v2/chat
   - POST /api/far/v2/chat/stream
   - GET  /api/far/v2/lookup/<section_number>
   - POST /api/far/v2/search

3. Example requests:
   curl http://localhost:5000/api/far/v2/lookup/2.201
   curl -X POST http://localhost:5000/api/far/v2/chat -H "Content-Type: application/json" -d '{{"message": "What is FAR 2.201?"}}'
""")


if __name__ == "__main__":
    main()




