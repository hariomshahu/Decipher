#!/usr/bin/env python3
"""
FAR Index Rebuilder

Complete rebuild of FAR knowledge base:
1. Delete old Pinecone index
2. Structure FAR data with official part titles and summaries
3. Upload structured data to S3
4. Create new Pinecone index with enhanced chunks + part summaries
5. Verify the index

Usage:
    python far_rebuild_index.py
"""

import os
import sys
import json
import time
import boto3
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from pinecone import Pinecone, ServerlessSpec
from dotenv import load_dotenv

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
S3_BUCKET = os.getenv('S3_BUCKET', 'usaid-processed-files')
FAR_INDEX_NAME = os.getenv('FAR_INDEX_NAME', 'far-compliance-index')
S3_FAR_PREFIX = 'far/'

# Embedding configuration
EMBEDDING_MODEL = 'amazon.titan-embed-text-v2:0'
EMBEDDING_DIMENSION = 1024

# AWS Nova for summaries
region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'us'
NOVA_MODEL_ID = f'{region_prefix}.amazon.nova-pro-v1:0'

# Batch settings
BATCH_SIZE = 50
RATE_LIMIT_DELAY = 0.3

# Official FAR Part titles from https://www.acquisition.gov/browse/index/far
FAR_PARTS = {
    1: "Federal Acquisition Regulations System",
    2: "Definitions of Words and Terms",
    3: "Improper Business Practices and Personal Conflicts of Interest",
    4: "Administrative and Information Matters",
    5: "Publicizing Contract Actions",
    6: "Competition Requirements",
    7: "Acquisition Planning",
    8: "Required Sources of Supplies and Services",
    9: "Contractor Qualifications",
    10: "Market Research",
    11: "Describing Agency Needs",
    12: "Acquisition of Commercial Products and Commercial Services",
    13: "Simplified Acquisition Procedures",
    14: "Sealed Bidding",
    15: "Contracting by Negotiation",
    16: "Types of Contracts",
    17: "Special Contracting Methods",
    18: "Emergency Acquisitions",
    19: "Small Business Programs",
    20: "Reserved",
    21: "Reserved",
    22: "Application of Labor Laws to Government Acquisitions",
    23: "Environment, Sustainable Acquisition, and Material Safety",
    24: "Protection of Privacy and Freedom of Information",
    25: "Foreign Acquisition",
    26: "Other Socioeconomic Programs",
    27: "Patents, Data, and Copyrights",
    28: "Bonds and Insurance",
    29: "Taxes",
    30: "Cost Accounting Standards Administration",
    31: "Contract Cost Principles and Procedures",
    32: "Contract Financing",
    33: "Protests, Disputes, and Appeals",
    34: "Major System Acquisition",
    35: "Research and Development Contracting",
    36: "Construction and Architect-Engineer Contracts",
    37: "Service Contracting",
    38: "Federal Supply Schedule Contracting",
    39: "Acquisition of Information Technology",
    40: "Information Security and Supply Chain Security",
    41: "Acquisition of Utility Services",
    42: "Contract Administration and Audit Services",
    43: "Contract Modifications",
    44: "Subcontracting Policies and Procedures",
    45: "Government Property",
    46: "Quality Assurance",
    47: "Transportation",
    48: "Value Engineering",
    49: "Termination of Contracts",
    50: "Extraordinary Contractual Actions and the Safety Act",
    51: "Use of Government Sources by Contractors",
    52: "Solicitation Provisions and Contract Clauses",
    53: "Forms"
}


class FARIndexRebuilder:
    """Complete FAR index rebuild with S3 storage"""
    
    def __init__(self):
        self.pc = Pinecone(api_key=PINECONE_API_KEY)
        self.bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)
        self.s3_client = boto3.client('s3', region_name=AWS_REGION)
        self.index = None
        self.chunks = []
        self.parts_data = {}
        self.part_summaries = []
        
    def delete_old_index(self) -> bool:
        """Step 1: Delete the old Pinecone index"""
        print("\n" + "=" * 60)
        print("🗑️  STEP 1: Delete Old Pinecone Index")
        print("=" * 60)
        
        existing_indexes = [idx.name for idx in self.pc.list_indexes()]
        
        if FAR_INDEX_NAME in existing_indexes:
            print(f"   Found existing index: {FAR_INDEX_NAME}")
            print(f"   Deleting...")
            self.pc.delete_index(FAR_INDEX_NAME)
            
            # Wait for deletion to complete
            print("   Waiting for deletion to complete...", end="", flush=True)
            for _ in range(30):  # Wait up to 30 seconds
                time.sleep(1)
                print(".", end="", flush=True)
                current_indexes = [idx.name for idx in self.pc.list_indexes()]
                if FAR_INDEX_NAME not in current_indexes:
                    break
            print()
            
            print(f"   ✅ Index '{FAR_INDEX_NAME}' deleted successfully")
            return True
        else:
            print(f"   ℹ️  Index '{FAR_INDEX_NAME}' does not exist (already clean)")
            return True
    
    def load_and_structure_data(self, chunks_file: str = "far_chunks.json") -> Dict:
        """Step 2: Load chunks and organize by FAR part"""
        print("\n" + "=" * 60)
        print("📁 STEP 2: Load and Structure FAR Data")
        print("=" * 60)
        
        # Load chunks
        print(f"   Loading chunks from {chunks_file}...")
        with open(chunks_file) as f:
            self.chunks = json.load(f)
        print(f"   ✅ Loaded {len(self.chunks):,} chunks")
        
        # Organize by part
        self.parts_data = {i: [] for i in range(1, 54)}
        
        for chunk in self.chunks:
            part = chunk.get('part', '')
            if 'Part ' in part:
                try:
                    part_num = int(part.replace('Part ', ''))
                    if 1 <= part_num <= 53:
                        # Enhance chunk with official title
                        chunk['part_title'] = FAR_PARTS.get(part_num, "")
                        chunk['part_url'] = f"https://www.acquisition.gov/far/part-{part_num}"
                        self.parts_data[part_num].append(chunk)
                except ValueError:
                    pass
        
        # Print distribution
        print("\n   📊 Chunks by Part:")
        for part_num in sorted(self.parts_data.keys()):
            count = len(self.parts_data[part_num])
            if count > 0:
                title = FAR_PARTS.get(part_num, "Unknown")[:35]
                print(f"      Part {part_num:2d}: {count:4d} chunks - {title}")
        
        return {"total_chunks": len(self.chunks), "parts": len([p for p in self.parts_data.values() if p])}
    
    def generate_part_summaries(self) -> List[Dict]:
        """Step 3: Generate AI summaries for each FAR part"""
        print("\n" + "=" * 60)
        print("🤖 STEP 3: Generate Part Summaries (using Nova Pro)")
        print("=" * 60)
        
        self.part_summaries = []
        
        for part_num in range(1, 54):
            chunks = self.parts_data.get(part_num, [])
            title = FAR_PARTS.get(part_num, "Unknown")
            
            if not chunks or title == "Reserved":
                # Create minimal summary for empty/reserved parts
                summary = {
                    "chunk_id": f"far_part_{part_num}_summary",
                    "chunk_type": "part_summary",
                    "part": f"Part {part_num}",
                    "part_num": part_num,
                    "part_title": title,
                    "part_url": f"https://www.acquisition.gov/far/part-{part_num}",
                    "text": f"FAR Part {part_num} - {title}. This part is currently reserved and contains no substantive content.",
                    "chunk_count": 0
                }
                self.part_summaries.append(summary)
                continue
            
            # Sample content from chunks
            sample_texts = []
            for chunk in chunks[:15]:
                text = chunk.get('text', '')[:400]
                sample_texts.append(text)
            combined_sample = "\n\n".join(sample_texts)[:4000]
            
            # Extract sections/subparts
            sections = sorted(set(c.get('section', '') for c in chunks if c.get('section')))[:15]
            subparts = sorted(set(c.get('subpart', '') for c in chunks if c.get('subpart')))
            
            # Generate AI summary
            print(f"   Generating summary for Part {part_num}: {title[:40]}...", end=" ", flush=True)
            
            try:
                prompt = f"""You are a Federal Acquisition Regulation (FAR) expert. Write a comprehensive 2-3 paragraph summary of FAR Part {part_num} - {title}.

Sample content from this part:
{combined_sample}

Your summary should:
1. Explain what this part covers and its purpose
2. Highlight key requirements and provisions
3. Explain why it matters for government contractors and contracting officers

Be specific and factual. Start directly with the content (no preamble like "This part covers...")."""

                response = self.bedrock_runtime.converse(
                    modelId=NOVA_MODEL_ID,
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                    inferenceConfig={"maxTokens": 600, "temperature": 0.2}
                )
                
                ai_summary = response['output']['message']['content'][0]['text']
                print("✅")
                
            except Exception as e:
                print(f"⚠️ Error: {e}")
                ai_summary = f"FAR Part {part_num} - {title} establishes policies and procedures related to {title.lower()}."
            
            # Build comprehensive summary chunk
            summary_text = f"""FAR Part {part_num} - {title}

OVERVIEW:
{ai_summary}

KEY SECTIONS:
{chr(10).join(f"• {s}" for s in sections[:10]) if sections else "See individual sections within this part."}

This part contains {len(chunks)} indexed sections covering {title.lower()}.

Reference: https://www.acquisition.gov/far/part-{part_num}"""

            summary = {
                "chunk_id": f"far_part_{part_num}_summary",
                "chunk_type": "part_summary",
                "part": f"Part {part_num}",
                "part_num": part_num,
                "part_title": title,
                "part_url": f"https://www.acquisition.gov/far/part-{part_num}",
                "text": summary_text,
                "ai_summary": ai_summary,
                "sections": sections,
                "subparts": subparts,
                "chunk_count": len(chunks)
            }
            
            self.part_summaries.append(summary)
            time.sleep(0.3)  # Rate limiting
        
        print(f"\n   ✅ Generated {len(self.part_summaries)} part summaries")
        return self.part_summaries
    
    def upload_to_s3(self) -> Dict:
        """Step 4: Upload structured data to S3"""
        print("\n" + "=" * 60)
        print("☁️  STEP 4: Upload Structured Data to S3")
        print("=" * 60)
        
        uploads = {}
        
        # 1. Upload master index
        master_index = {
            "version": "FAC 2025-06",
            "effective_date": "2025-10-01",
            "source": "https://www.acquisition.gov/browse/index/far",
            "created_at": datetime.now().isoformat(),
            "total_chunks": len(self.chunks),
            "total_parts": 53,
            "parts": [
                {
                    "part": part_num,
                    "title": FAR_PARTS.get(part_num, "Unknown"),
                    "chunk_count": len(self.parts_data.get(part_num, [])),
                    "url": f"https://www.acquisition.gov/far/part-{part_num}"
                }
                for part_num in range(1, 54)
            ]
        }
        
        key = f"{S3_FAR_PREFIX}far_index.json"
        self.s3_client.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(master_index, indent=2),
            ContentType='application/json'
        )
        uploads['index'] = key
        print(f"   ✅ Uploaded master index: s3://{S3_BUCKET}/{key}")
        
        # 2. Upload all summaries
        key = f"{S3_FAR_PREFIX}summaries/all_summaries.json"
        self.s3_client.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(self.part_summaries, indent=2),
            ContentType='application/json'
        )
        uploads['all_summaries'] = key
        print(f"   ✅ Uploaded all summaries: s3://{S3_BUCKET}/{key}")
        
        # 3. Upload individual part summaries
        for summary in self.part_summaries:
            part_num = summary['part_num']
            key = f"{S3_FAR_PREFIX}summaries/part_{part_num}_summary.json"
            self.s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=key,
                Body=json.dumps(summary, indent=2),
                ContentType='application/json'
            )
        print(f"   ✅ Uploaded {len(self.part_summaries)} individual part summaries")
        
        # 4. Upload enhanced chunks
        enhanced_chunks = []
        for chunk in self.chunks:
            part = chunk.get('part', '')
            if 'Part ' in part:
                try:
                    part_num = int(part.replace('Part ', ''))
                    chunk['part_title'] = FAR_PARTS.get(part_num, "")
                    chunk['part_url'] = f"https://www.acquisition.gov/far/part-{part_num}"
                except ValueError:
                    pass
            enhanced_chunks.append(chunk)
        
        key = f"{S3_FAR_PREFIX}chunks/far_chunks_enhanced.json"
        self.s3_client.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(enhanced_chunks, indent=2),
            ContentType='application/json'
        )
        uploads['enhanced_chunks'] = key
        print(f"   ✅ Uploaded enhanced chunks: s3://{S3_BUCKET}/{key}")
        
        # 5. Upload chunks by part
        for part_num in range(1, 54):
            chunks = self.parts_data.get(part_num, [])
            if chunks:
                key = f"{S3_FAR_PREFIX}parts/part_{part_num}_chunks.json"
                self.s3_client.put_object(
                    Bucket=S3_BUCKET,
                    Key=key,
                    Body=json.dumps(chunks, indent=2),
                    ContentType='application/json'
                )
        parts_with_chunks = len([p for p in self.parts_data.values() if p])
        print(f"   ✅ Uploaded chunks for {parts_with_chunks} parts")
        
        return uploads
    
    def generate_embedding(self, text: str) -> List[float]:
        """Generate embedding using AWS Titan"""
        try:
            response = self.bedrock_runtime.invoke_model(
                modelId=EMBEDDING_MODEL,
                body=json.dumps({
                    "inputText": text[:8000]  # Titan limit
                }),
                contentType='application/json',
                accept='application/json'
            )
            
            result = json.loads(response['body'].read())
            return result['embedding']
            
        except Exception as e:
            print(f"   ⚠️ Embedding error: {e}")
            return [0.0] * EMBEDDING_DIMENSION
    
    def create_new_index(self) -> bool:
        """Step 5: Create new Pinecone index and populate it"""
        print("\n" + "=" * 60)
        print("🔧 STEP 5: Create New Pinecone Index")
        print("=" * 60)
        
        # Create index
        print(f"   Creating index: {FAR_INDEX_NAME}")
        self.pc.create_index(
            name=FAR_INDEX_NAME,
            dimension=EMBEDDING_DIMENSION,
            metric='cosine',
            spec=ServerlessSpec(
                cloud='aws',
                region='us-east-1'
            )
        )
        
        # Wait for index to be ready
        print("   Waiting for index to be ready...", end="", flush=True)
        for _ in range(60):
            time.sleep(1)
            print(".", end="", flush=True)
            try:
                desc = self.pc.describe_index(FAR_INDEX_NAME)
                if desc.status.ready:
                    break
            except:
                pass
        print()
        
        self.index = self.pc.Index(FAR_INDEX_NAME)
        print(f"   ✅ Index '{FAR_INDEX_NAME}' created and ready")
        
        # Index part summaries FIRST (high priority)
        print("\n   📝 Indexing Part Summaries...")
        summary_vectors = []
        for summary in self.part_summaries:
            print(f"      Embedding Part {summary['part_num']} summary...", end=" ", flush=True)
            embedding = self.generate_embedding(summary['text'])
            
            vector = {
                "id": summary['chunk_id'],
                "values": embedding,
                "metadata": {
                    "text": summary['text'][:30000],
                    "part": summary['part'],
                    "part_num": summary['part_num'],
                    "part_title": summary['part_title'],
                    "part_url": summary['part_url'],
                    "chunk_type": "part_summary",
                    "source": "FAR",
                    "priority": "high"
                }
            }
            summary_vectors.append(vector)
            print("✅")
            time.sleep(0.2)
        
        # Upsert summaries
        self.index.upsert(vectors=summary_vectors)
        print(f"   ✅ Indexed {len(summary_vectors)} part summaries")
        
        # Index regular chunks
        print(f"\n   📄 Indexing {len(self.chunks):,} document chunks...")
        
        vectors = []
        indexed = 0
        errors = 0
        
        for i, chunk in enumerate(self.chunks):
            try:
                # Generate embedding
                text = chunk.get('text', '')
                if not text:
                    continue
                
                embedding = self.generate_embedding(text)
                
                # Extract part number
                part = chunk.get('part', '')
                part_num = 0
                if 'Part ' in part:
                    try:
                        part_num = int(part.replace('Part ', ''))
                    except ValueError:
                        pass
                
                # Ensure no None values in metadata (Pinecone requirement)
                vector = {
                    "id": chunk.get('chunk_id', f"chunk_{i}"),
                    "values": embedding,
                    "metadata": {
                        "text": text[:30000],
                        "part": part or "",
                        "part_num": part_num or 0,
                        "part_title": FAR_PARTS.get(part_num, "") or "",
                        "part_url": f"https://www.acquisition.gov/far/part-{part_num}" if part_num else "",
                        "subpart": chunk.get('subpart') or "",
                        "section": chunk.get('section') or "",
                        "title": chunk.get('title') or "",
                        "chunk_type": "section",
                        "source": "FAR"
                    }
                }
                vectors.append(vector)
                
                # Batch upsert
                if len(vectors) >= BATCH_SIZE:
                    self.index.upsert(vectors=vectors)
                    indexed += len(vectors)
                    vectors = []
                    print(f"      Progress: {indexed:,}/{len(self.chunks):,} ({100*indexed//len(self.chunks)}%)", end="\r")
                    time.sleep(RATE_LIMIT_DELAY)
                    
            except Exception as e:
                errors += 1
                if errors <= 5:
                    print(f"\n      ⚠️ Error on chunk {i}: {e}")
        
        # Final batch
        if vectors:
            self.index.upsert(vectors=vectors)
            indexed += len(vectors)
        
        print(f"\n   ✅ Indexed {indexed:,} chunks ({errors} errors)")
        
        return True
    
    def verify_index(self) -> Dict:
        """Step 6: Verify the new index works correctly"""
        print("\n" + "=" * 60)
        print("✅ STEP 6: Verify Index")
        print("=" * 60)
        
        time.sleep(2)  # Allow index to settle
        
        # Get index stats
        stats = self.index.describe_index_stats()
        print(f"   Total vectors: {stats.total_vector_count:,}")
        
        # Test queries
        test_queries = [
            ("What is FAR Part 1 about?", "Part 1"),
            ("What is FAR Part 31 about?", "Part 31"),
            ("cost allowability", "Part 31"),
            ("small business", "Part 19"),
            ("contract clauses", "Part 52"),
        ]
        
        print("\n   🧪 Testing queries:")
        results = []
        
        for query, expected_part in test_queries:
            embedding = self.generate_embedding(query)
            response = self.index.query(
                vector=embedding,
                top_k=3,
                include_metadata=True
            )
            
            top_match = response.matches[0] if response.matches else None
            if top_match:
                found_part = top_match.metadata.get('part', 'Unknown')
                chunk_type = top_match.metadata.get('chunk_type', 'Unknown')
                score = top_match.score
                
                status = "✅" if expected_part in found_part else "⚠️"
                print(f"      {status} '{query[:30]}...' → {found_part} ({chunk_type}) [score: {score:.3f}]")
                results.append({
                    "query": query,
                    "expected": expected_part,
                    "found": found_part,
                    "match": expected_part in found_part
                })
            
            time.sleep(0.2)
        
        return {
            "total_vectors": stats.total_vector_count,
            "test_results": results
        }
    
    def run_full_rebuild(self, chunks_file: str = "far_chunks.json"):
        """Run the complete rebuild process"""
        print("\n" + "=" * 70)
        print("   🚀 FAR INDEX COMPLETE REBUILD")
        print("   " + "=" * 66)
        print(f"   Index Name:    {FAR_INDEX_NAME}")
        print(f"   S3 Bucket:     {S3_BUCKET}")
        print(f"   S3 Prefix:     {S3_FAR_PREFIX}")
        print(f"   Chunks File:   {chunks_file}")
        print("=" * 70)
        
        start_time = time.time()
        
        # Step 1: Delete old index
        self.delete_old_index()
        
        # Step 2: Load and structure data
        self.load_and_structure_data(chunks_file)
        
        # Step 3: Generate part summaries
        self.generate_part_summaries()
        
        # Step 4: Upload to S3
        self.upload_to_s3()
        
        # Step 5: Create and populate new index
        self.create_new_index()
        
        # Step 6: Verify
        verification = self.verify_index()
        
        elapsed = time.time() - start_time
        
        # Final summary
        print("\n" + "=" * 70)
        print("   ✅ REBUILD COMPLETE")
        print("=" * 70)
        print(f"   Total Time:        {elapsed/60:.1f} minutes")
        print(f"   Vectors Indexed:   {verification['total_vectors']:,}")
        print(f"   Part Summaries:    {len(self.part_summaries)}")
        print(f"   S3 Location:       s3://{S3_BUCKET}/{S3_FAR_PREFIX}")
        print("=" * 70)
        
        return verification


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Rebuild FAR Pinecone Index')
    parser.add_argument('--chunks-file', default='far_chunks.json', help='Input chunks file')
    parser.add_argument('--skip-summaries', action='store_true', help='Skip AI summary generation')
    
    args = parser.parse_args()
    
    rebuilder = FARIndexRebuilder()
    rebuilder.run_full_rebuild(args.chunks_file)


if __name__ == "__main__":
    main()




