"""
FAR S3 Storage Manager

Handles structured storage of FAR sections in S3:
- Individual section files
- Master index
- Sections lookup
- Cross-references graph
- Keyword index
"""

import os
import json
import boto3
from typing import Dict, List, Optional
from datetime import datetime
from .models import FARSection, FAR_PART_TITLES


class FARS3Storage:
    """Manage FAR data in S3 with structured indexes"""
    
    def __init__(self, bucket: str, prefix: str = "far_v2/"):
        self.bucket = bucket
        self.prefix = prefix
        self.s3 = boto3.client('s3')
        
        # In-memory indexes (loaded on init)
        self.sections_lookup: Dict[str, str] = {}  # section_id -> s3_path
        self.keyword_index: Dict[str, List[str]] = {}  # keyword -> [section_ids]
        self.cross_refs: Dict[str, Dict] = {}  # section_id -> {outgoing: [], incoming: []}
        
    def upload_section(self, section: FARSection):
        """Upload a single section to S3"""
        
        key = f"{self.prefix}parts/part_{section.part}/sections/{section.section_number}.json"
        
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=section.to_json(),
            ContentType='application/json'
        )
        
        return key
    
    def upload_sections(self, sections: Dict[str, FARSection]):
        """Upload all sections to S3"""
        
        print(f"\n☁️  Uploading {len(sections)} sections to S3...")
        
        for i, (section_id, section) in enumerate(sections.items()):
            self.upload_section(section)
            
            if (i + 1) % 100 == 0:
                print(f"   {i + 1}/{len(sections)} sections uploaded")
        
        print(f"   ✅ Uploaded {len(sections)} sections")
    
    def build_and_upload_master_index(self, sections: Dict[str, FARSection]):
        """Build and upload the master index"""
        
        print("\n📋 Building master index...")
        
        # Group sections by part
        parts_data = {}
        for section_id, section in sections.items():
            part = section.part
            if part not in parts_data:
                parts_data[part] = {
                    "part": part,
                    "title": FAR_PART_TITLES.get(part, f"Part {part}"),
                    "url": f"https://www.acquisition.gov/far/part-{part}",
                    "subparts": {},
                    "section_count": 0
                }
            
            # Add to subpart
            subpart = section.subpart or "general"
            if subpart not in parts_data[part]["subparts"]:
                parts_data[part]["subparts"][subpart] = {
                    "subpart": subpart,
                    "title": section.subpart_title or "",
                    "sections": []
                }
            
            parts_data[part]["subparts"][subpart]["sections"].append({
                "section": section.section_number,
                "title": section.title[:100],
                "url": section.official_url
            })
            parts_data[part]["section_count"] += 1
        
        # Convert subparts dict to list
        for part in parts_data:
            parts_data[part]["subparts"] = list(parts_data[part]["subparts"].values())
        
        master_index = {
            "version": "FAC 2025-06",
            "effective_date": "2025-10-01",
            "source": "https://www.acquisition.gov/browse/index/far",
            "created_at": datetime.now().isoformat(),
            "total_sections": len(sections),
            "total_parts": len(parts_data),
            "parts": [parts_data[p] for p in sorted(parts_data.keys())]
        }
        
        key = f"{self.prefix}index/master_index.json"
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(master_index, indent=2),
            ContentType='application/json'
        )
        
        print(f"   ✅ Uploaded master index: s3://{self.bucket}/{key}")
        
        return master_index
    
    def build_and_upload_sections_lookup(self, sections: Dict[str, FARSection]):
        """Build and upload the quick sections lookup"""
        
        print("\n🔍 Building sections lookup...")
        
        lookup = {}
        for section_id, section in sections.items():
            s3_path = f"{self.prefix}parts/part_{section.part}/sections/{section.section_number}.json"
            lookup[section.section_number] = {
                "s3_path": s3_path,
                "part": section.part,
                "title": section.title[:100],
                "url": section.official_url
            }
        
        key = f"{self.prefix}index/sections_lookup.json"
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(lookup, indent=2),
            ContentType='application/json'
        )
        
        self.sections_lookup = lookup
        
        print(f"   ✅ Uploaded sections lookup: s3://{self.bucket}/{key}")
        
        return lookup
    
    def build_and_upload_keyword_index(self, sections: Dict[str, FARSection]):
        """Build and upload the keyword index for fast lookups"""
        
        print("\n🔑 Building keyword index...")
        
        keyword_index = {}
        
        for section_id, section in sections.items():
            for keyword in section.keywords:
                keyword_lower = keyword.lower()
                if keyword_lower not in keyword_index:
                    keyword_index[keyword_lower] = []
                if section.section_number not in keyword_index[keyword_lower]:
                    keyword_index[keyword_lower].append(section.section_number)
        
        # Also add section numbers and titles as searchable
        for section_id, section in sections.items():
            # Add section number variations
            for variant in [section.section_number, section.section_number.replace('.', ''), 
                           section.section_number.replace('-', '')]:
                if variant not in keyword_index:
                    keyword_index[variant] = []
                if section.section_number not in keyword_index[variant]:
                    keyword_index[variant].append(section.section_number)
        
        key = f"{self.prefix}index/keyword_index.json"
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(keyword_index, indent=2),
            ContentType='application/json'
        )
        
        self.keyword_index = keyword_index
        
        print(f"   ✅ Uploaded keyword index ({len(keyword_index)} keywords): s3://{self.bucket}/{key}")
        
        return keyword_index
    
    def build_and_upload_cross_refs(self, sections: Dict[str, FARSection]):
        """Build and upload the cross-references graph"""
        
        print("\n🔗 Building cross-references graph...")
        
        cross_refs = {}
        
        for section_id, section in sections.items():
            cross_refs[section.section_number] = {
                "outgoing": [
                    {"id": ref.id, "type": ref.type, "context": ref.context[:100]}
                    for ref in section.references_out
                ],
                "incoming": [
                    {"id": ref.id, "type": ref.type, "context": ref.context[:100]}
                    for ref in section.references_in
                ]
            }
        
        key = f"{self.prefix}index/cross_references.json"
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(cross_refs, indent=2),
            ContentType='application/json'
        )
        
        self.cross_refs = cross_refs
        
        total_refs = sum(len(r["outgoing"]) + len(r["incoming"]) for r in cross_refs.values())
        print(f"   ✅ Uploaded cross-references ({total_refs} refs): s3://{self.bucket}/{key}")
        
        return cross_refs
    
    def build_and_upload_part_summaries(self, sections: Dict[str, FARSection], bedrock_client=None):
        """Build and upload part-level summaries"""
        
        print("\n📝 Building part summaries...")
        
        # Group sections by part
        parts_sections: Dict[int, List[FARSection]] = {}
        for section in sections.values():
            if section.part not in parts_sections:
                parts_sections[section.part] = []
            parts_sections[section.part].append(section)
        
        summaries = []
        
        for part_num in sorted(parts_sections.keys()):
            part_sections = parts_sections[part_num]
            title = FAR_PART_TITLES.get(part_num, f"Part {part_num}")
            
            # Build summary
            summary = {
                "part": part_num,
                "title": title,
                "url": f"https://www.acquisition.gov/far/part-{part_num}",
                "section_count": len(part_sections),
                "subparts": list(set(s.subpart for s in part_sections if s.subpart)),
                "key_sections": [
                    {"section": s.section_number, "title": s.title[:50]}
                    for s in sorted(part_sections, key=lambda x: len(x.references_in), reverse=True)[:10]
                ]
            }
            
            # Generate AI summary if client provided
            if bedrock_client and part_num not in [20, 21]:  # Skip reserved parts
                try:
                    sample_text = "\n".join([s.full_text[:300] for s in part_sections[:5]])
                    prompt = f"""Summarize FAR Part {part_num} - {title} in 2-3 sentences:

{sample_text}

Summary:"""
                    
                    response = bedrock_client.converse(
                        modelId="us.amazon.nova-pro-v1:0",
                        messages=[{"role": "user", "content": [{"text": prompt}]}],
                        inferenceConfig={"maxTokens": 150, "temperature": 0.2}
                    )
                    
                    summary["ai_summary"] = response['output']['message']['content'][0]['text'].strip()
                    
                except Exception as e:
                    summary["ai_summary"] = f"FAR Part {part_num} covers {title.lower()}."
            
            summaries.append(summary)
            
            # Upload individual part summary
            key = f"{self.prefix}parts/part_{part_num}/_metadata.json"
            self.s3.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=json.dumps(summary, indent=2),
                ContentType='application/json'
            )
        
        # Upload all summaries together
        key = f"{self.prefix}index/part_summaries.json"
        self.s3.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(summaries, indent=2),
            ContentType='application/json'
        )
        
        print(f"   ✅ Uploaded {len(summaries)} part summaries")
        
        return summaries
    
    def upload_all(self, sections: Dict[str, FARSection], bedrock_client=None):
        """Upload all data to S3"""
        
        print(f"\n{'='*60}")
        print(f"☁️  Uploading FAR data to s3://{self.bucket}/{self.prefix}")
        print(f"{'='*60}")
        
        # Upload sections
        self.upload_sections(sections)
        
        # Build and upload indexes
        self.build_and_upload_master_index(sections)
        self.build_and_upload_sections_lookup(sections)
        self.build_and_upload_keyword_index(sections)
        self.build_and_upload_cross_refs(sections)
        self.build_and_upload_part_summaries(sections, bedrock_client)
        
        print(f"\n{'='*60}")
        print(f"✅ All FAR data uploaded to S3")
        print(f"{'='*60}")
    
    # === Read methods ===
    
    def load_indexes(self):
        """Load all indexes into memory"""
        
        print("\n📥 Loading indexes from S3...")
        
        try:
            # Load sections lookup
            response = self.s3.get_object(
                Bucket=self.bucket,
                Key=f"{self.prefix}index/sections_lookup.json"
            )
            self.sections_lookup = json.loads(response['Body'].read())
            print(f"   ✅ Loaded sections lookup ({len(self.sections_lookup)} sections)")
            
            # Load keyword index
            response = self.s3.get_object(
                Bucket=self.bucket,
                Key=f"{self.prefix}index/keyword_index.json"
            )
            self.keyword_index = json.loads(response['Body'].read())
            print(f"   ✅ Loaded keyword index ({len(self.keyword_index)} keywords)")
            
            # Load cross-references
            response = self.s3.get_object(
                Bucket=self.bucket,
                Key=f"{self.prefix}index/cross_references.json"
            )
            self.cross_refs = json.loads(response['Body'].read())
            print(f"   ✅ Loaded cross-references ({len(self.cross_refs)} sections)")
            
        except Exception as e:
            print(f"   ⚠️ Error loading indexes: {e}")
    
    def get_section(self, section_number: str) -> Optional[FARSection]:
        """Get a section by its number"""
        
        if section_number not in self.sections_lookup:
            return None
        
        s3_path = self.sections_lookup[section_number]["s3_path"]
        
        try:
            response = self.s3.get_object(Bucket=self.bucket, Key=s3_path)
            data = json.loads(response['Body'].read())
            return FARSection.from_dict(data)
        except Exception as e:
            print(f"Error loading section {section_number}: {e}")
            return None
    
    def search_keywords(self, keywords: List[str], limit: int = 20) -> List[str]:
        """Search sections by keywords"""
        
        results = {}
        
        for keyword in keywords:
            keyword_lower = keyword.lower()
            if keyword_lower in self.keyword_index:
                for section_id in self.keyword_index[keyword_lower]:
                    results[section_id] = results.get(section_id, 0) + 1
        
        # Sort by match count
        sorted_results = sorted(results.items(), key=lambda x: x[1], reverse=True)
        
        return [r[0] for r in sorted_results[:limit]]
    
    def get_references(self, section_number: str) -> Dict:
        """Get cross-references for a section"""
        
        return self.cross_refs.get(section_number, {"outgoing": [], "incoming": []})




