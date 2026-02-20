#!/usr/bin/env python3
"""
FAR Structured Processor

Creates hierarchical, well-organized FAR data structure:
1. Part-level summaries for "What is Part X about" queries
2. Section-level chunks for detailed queries
3. Master index for navigation

Based on official FAR structure from https://www.acquisition.gov/browse/index/far
"""

import os
import json
import boto3
from typing import Dict, List
from dotenv import load_dotenv

load_dotenv()

# Official FAR Part titles from Acquisition.gov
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

# Key parts for specific query types
KEY_PARTS = {
    "allowability": [31],
    "cost_principles": [31],
    "clauses": [52],
    "provisions": [52],
    "small_business": [19],
    "subcontracting": [44, 19],
    "cpsr": [44],
    "labor": [22],
    "competition": [6],
    "contract_types": [16],
    "termination": [49],
    "modifications": [43],
    "property": [45],
    "quality": [46],
    "audit": [42],
    "financing": [32],
    "cas": [30],
    "protests": [33],
    "cybersecurity": [40, 39],
    "commercial": [12]
}


class FARStructuredProcessor:
    """Process FAR data into structured hierarchy"""
    
    def __init__(self, chunks_file: str = "far_chunks.json"):
        self.chunks_file = chunks_file
        self.chunks = []
        self.parts_data = {}
        
        # Load existing chunks
        if os.path.exists(chunks_file):
            with open(chunks_file) as f:
                self.chunks = json.load(f)
            print(f"✓ Loaded {len(self.chunks)} chunks from {chunks_file}")
    
    def organize_by_part(self) -> Dict:
        """Organize chunks by FAR part number"""
        self.parts_data = {i: [] for i in range(1, 54)}
        
        for chunk in self.chunks:
            part = chunk.get('part', '')
            # Extract part number from "Part 31" format
            if 'Part ' in part:
                try:
                    part_num = int(part.replace('Part ', ''))
                    if 1 <= part_num <= 53:
                        self.parts_data[part_num].append(chunk)
                except ValueError:
                    pass
        
        # Print stats
        print("\n📊 Chunks by Part:")
        for part_num in sorted(self.parts_data.keys()):
            count = len(self.parts_data[part_num])
            if count > 0:
                title = FAR_PARTS.get(part_num, "Unknown")[:40]
                print(f"   Part {part_num:2d}: {count:4d} chunks - {title}")
        
        return self.parts_data
    
    def generate_part_summary(self, part_num: int, bedrock_client=None) -> Dict:
        """Generate a summary for a specific FAR part"""
        chunks = self.parts_data.get(part_num, [])
        title = FAR_PARTS.get(part_num, "Unknown")
        
        if not chunks:
            return {
                "part": part_num,
                "title": title,
                "summary": f"FAR Part {part_num} - {title}",
                "chunk_count": 0
            }
        
        # Extract key content from chunks
        sections = set()
        subparts = set()
        sample_text = []
        
        for chunk in chunks[:20]:  # Sample first 20 chunks
            if chunk.get('section'):
                sections.add(chunk['section'])
            if chunk.get('subpart'):
                subparts.add(chunk['subpart'])
            sample_text.append(chunk.get('text', '')[:300])
        
        # Build summary
        combined_text = "\n".join(sample_text)[:5000]
        
        summary = {
            "part": part_num,
            "title": title,
            "official_citation": f"48 CFR Part {part_num}",
            "url": f"https://www.acquisition.gov/far/part-{part_num}",
            "chunk_count": len(chunks),
            "sections": sorted(list(sections))[:20],
            "subparts": sorted(list(subparts)),
            "sample_content": combined_text[:2000],
            "chunk_type": "part_summary"
        }
        
        # Generate AI summary if Bedrock client provided
        if bedrock_client and chunks:
            try:
                prompt = f"""Summarize FAR Part {part_num} - {title} in 2-3 paragraphs.

Sample content from this part:
{combined_text[:3000]}

Provide:
1. A brief overview of what this part covers
2. Key topics and requirements
3. Why it matters for government contractors

Be specific to this FAR part. Do not include generic information."""

                response = bedrock_client.converse(
                    modelId="us.amazon.nova-pro-v1:0",
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                    inferenceConfig={"maxTokens": 500, "temperature": 0.3}
                )
                
                ai_summary = response['output']['message']['content'][0]['text']
                summary['ai_summary'] = ai_summary
                print(f"   ✓ Generated AI summary for Part {part_num}")
                
            except Exception as e:
                print(f"   ⚠️ Could not generate AI summary for Part {part_num}: {e}")
        
        return summary
    
    def create_master_index(self) -> Dict:
        """Create master FAR index"""
        index = {
            "version": "FAC 2025-06",
            "effective_date": "2025-10-01",
            "source": "https://www.acquisition.gov/browse/index/far",
            "total_chunks": len(self.chunks),
            "parts": []
        }
        
        for part_num in range(1, 54):
            chunks = self.parts_data.get(part_num, [])
            index["parts"].append({
                "part": part_num,
                "title": FAR_PARTS.get(part_num, "Unknown"),
                "chunk_count": len(chunks),
                "url": f"https://www.acquisition.gov/far/part-{part_num}"
            })
        
        return index
    
    def create_enhanced_chunks(self) -> List[Dict]:
        """Create enhanced chunks with official part titles"""
        enhanced = []
        
        for chunk in self.chunks:
            part = chunk.get('part', '')
            part_num = None
            
            if 'Part ' in part:
                try:
                    part_num = int(part.replace('Part ', ''))
                except ValueError:
                    pass
            
            # Add official title
            enhanced_chunk = chunk.copy()
            if part_num and part_num in FAR_PARTS:
                enhanced_chunk['part_title'] = FAR_PARTS[part_num]
                enhanced_chunk['part_url'] = f"https://www.acquisition.gov/far/part-{part_num}"
            
            enhanced.append(enhanced_chunk)
        
        return enhanced
    
    def export_structured_data(self, output_dir: str = "far_structured"):
        """Export all structured data to files"""
        os.makedirs(output_dir, exist_ok=True)
        os.makedirs(f"{output_dir}/summaries", exist_ok=True)
        
        # Organize chunks
        self.organize_by_part()
        
        # Create master index
        index = self.create_master_index()
        with open(f"{output_dir}/far_index.json", 'w') as f:
            json.dump(index, f, indent=2)
        print(f"\n✓ Created master index: {output_dir}/far_index.json")
        
        # Create part summaries
        print("\n📝 Generating part summaries...")
        summaries = []
        for part_num in range(1, 54):
            summary = self.generate_part_summary(part_num)
            summaries.append(summary)
            
            # Save individual summary
            with open(f"{output_dir}/summaries/part_{part_num}_summary.json", 'w') as f:
                json.dump(summary, f, indent=2)
        
        # Save all summaries together
        with open(f"{output_dir}/all_summaries.json", 'w') as f:
            json.dump(summaries, f, indent=2)
        print(f"✓ Created {len(summaries)} part summaries")
        
        # Create enhanced chunks
        enhanced = self.create_enhanced_chunks()
        with open(f"{output_dir}/far_chunks_enhanced.json", 'w') as f:
            json.dump(enhanced, f, indent=2)
        print(f"✓ Created enhanced chunks: {output_dir}/far_chunks_enhanced.json")
        
        return {
            "index": index,
            "summaries": summaries,
            "enhanced_chunks": len(enhanced)
        }
    
    def upload_to_s3(self, bucket: str, prefix: str = "far/"):
        """Upload structured data to S3"""
        s3_client = boto3.client('s3')
        output_dir = "far_structured"
        
        # Upload all files
        for root, dirs, files in os.walk(output_dir):
            for file in files:
                local_path = os.path.join(root, file)
                s3_key = prefix + local_path.replace(output_dir + "/", "")
                
                print(f"   Uploading {s3_key}...")
                s3_client.upload_file(local_path, bucket, s3_key)
        
        print(f"\n✓ Uploaded to s3://{bucket}/{prefix}")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Create structured FAR data')
    parser.add_argument('--chunks-file', default='far_chunks.json', help='Input chunks file')
    parser.add_argument('--output-dir', default='far_structured', help='Output directory')
    parser.add_argument('--upload-s3', type=str, help='S3 bucket to upload to')
    parser.add_argument('--s3-prefix', default='far/', help='S3 prefix')
    
    args = parser.parse_args()
    
    processor = FARStructuredProcessor(args.chunks_file)
    result = processor.export_structured_data(args.output_dir)
    
    print("\n" + "=" * 60)
    print("📊 Summary:")
    print(f"   Total chunks: {result['index']['total_chunks']}")
    print(f"   Part summaries: {len(result['summaries'])}")
    print(f"   Enhanced chunks: {result['enhanced_chunks']}")
    
    if args.upload_s3:
        processor.upload_to_s3(args.upload_s3, args.s3_prefix)
    
    print("\n✅ Structured FAR data created successfully!")


if __name__ == "__main__":
    main()




