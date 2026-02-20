"""
FAR Parser

Converts raw FAR data into structured FARSection objects with:
- Proper hierarchy (Part → Subpart → Section)
- Cross-references extracted
- Keywords extracted
- Official URLs
"""

import os
import re
import json
from typing import Dict, List, Optional, Tuple
from .models import FARSection, FARReference, FAR_PART_TITLES


class FARParser:
    """Parse FAR content into structured sections"""
    
    def __init__(self):
        self.sections: Dict[str, FARSection] = {}
        self.cross_refs: Dict[str, List[str]] = {}  # section_id -> [referenced_ids]
        
    def parse_section_number(self, text: str) -> Optional[Tuple[int, str, str]]:
        """
        Parse section number from text.
        
        Returns: (part_number, subpart, section_number) or None
        
        Examples:
            "2.101" -> (2, "2.1", "2.101")
            "31.205-6" -> (31, "31.2", "31.205-6")
            "52.212-4" -> (52, "52.2", "52.212-4")
        """
        # Match patterns like 2.101, 31.205-6, 52.212-4
        match = re.match(r'^(\d{1,2})\.(\d{1,3})(?:-(\d+))?$', text.strip())
        if match:
            part = int(match.group(1))
            subpart_num = match.group(2)
            subsection = match.group(3)
            
            # Determine subpart (first digit after the dot)
            subpart = f"{part}.{subpart_num[0]}"
            
            if subsection:
                section_number = f"{part}.{subpart_num}-{subsection}"
            else:
                section_number = f"{part}.{subpart_num}"
            
            return (part, subpart, section_number)
        
        return None
    
    def extract_title_from_text(self, text: str, section_number: str) -> str:
        """Extract section title from text content"""
        # Look for title pattern: section number followed by title
        pattern = rf'{re.escape(section_number)}\s+([A-Z][^.]+\.?)'
        match = re.search(pattern, text[:500])
        if match:
            return match.group(1).strip()
        
        # Fallback: use first sentence
        sentences = text.split('.')
        if sentences:
            return sentences[0].strip()[:100]
        
        return f"Section {section_number}"
    
    def parse_chunk(self, chunk: Dict) -> Optional[FARSection]:
        """Convert a raw chunk to FARSection"""
        
        section_str = chunk.get('section', '')
        if not section_str:
            return None
        
        # Parse section number
        parsed = self.parse_section_number(section_str)
        if not parsed:
            # Try to extract from text
            text = chunk.get('text', '')
            match = re.search(r'(\d{1,2}\.\d{1,3}(?:-\d+)?)', text[:100])
            if match:
                parsed = self.parse_section_number(match.group(1))
        
        if not parsed:
            return None
        
        part, subpart, section_number = parsed
        
        # Get text content
        text = chunk.get('text', '').strip()
        if not text:
            return None
        
        # Get or extract title
        title = chunk.get('title', '') or self.extract_title_from_text(text, section_number)
        
        # Determine subpart title (if available)
        subpart_title = chunk.get('subpart_title', '')
        
        # Create section
        section = FARSection(
            id=f"far-{section_number}",
            section_number=section_number,
            citation=f"FAR {section_number}",
            title=title,
            part=part,
            part_title=FAR_PART_TITLES.get(part, f"Part {part}"),
            subpart=subpart,
            subpart_title=subpart_title,
            parent_section=None,
            child_sections=[],
            full_text=text,
            plain_summary=None,
            keywords=[]
        )
        
        # Extract references and keywords
        section.references_out = section.extract_references()
        section.keywords = section.extract_keywords()
        
        return section
    
    def parse_chunks_file(self, chunks_file: str) -> Dict[str, FARSection]:
        """Parse all chunks from a JSON file"""
        
        print(f"📖 Parsing chunks from {chunks_file}...")
        
        with open(chunks_file) as f:
            chunks = json.load(f)
        
        print(f"   Found {len(chunks)} raw chunks")
        
        # Group chunks by section to combine content
        section_chunks: Dict[str, List[Dict]] = {}
        
        for chunk in chunks:
            section = chunk.get('section', '')
            if section:
                if section not in section_chunks:
                    section_chunks[section] = []
                section_chunks[section].append(chunk)
        
        print(f"   Found {len(section_chunks)} unique sections")
        
        # Parse each section
        for section_id, section_chunk_list in section_chunks.items():
            # Combine text from all chunks for this section
            combined_text = "\n\n".join([c.get('text', '') for c in section_chunk_list])
            
            # Use first chunk as base
            base_chunk = section_chunk_list[0].copy()
            base_chunk['text'] = combined_text
            
            section = self.parse_chunk(base_chunk)
            if section:
                self.sections[section.section_number] = section
        
        print(f"   ✅ Parsed {len(self.sections)} sections")
        
        return self.sections
    
    def build_cross_references(self):
        """Build bidirectional cross-reference links"""
        
        print("\n🔗 Building cross-reference graph...")
        
        # First pass: collect all outgoing references
        for section_id, section in self.sections.items():
            for ref in section.references_out:
                ref_id = ref.id
                
                # Track reverse reference
                if ref_id not in self.cross_refs:
                    self.cross_refs[ref_id] = []
                self.cross_refs[ref_id].append(section_id)
        
        # Second pass: add incoming references
        for ref_id, referencing_sections in self.cross_refs.items():
            if ref_id in self.sections:
                target_section = self.sections[ref_id]
                for source_id in referencing_sections:
                    if source_id in self.sections:
                        source_section = self.sections[source_id]
                        target_section.references_in.append(FARReference(
                            id=source_id,
                            type="section",
                            context=f"Referenced by {source_section.citation}"
                        ))
        
        # Count references
        total_refs = sum(len(s.references_out) + len(s.references_in) for s in self.sections.values())
        print(f"   ✅ Built {total_refs} cross-references")
    
    def build_hierarchy(self):
        """Build parent-child relationships between sections"""
        
        print("\n📊 Building section hierarchy...")
        
        # Group by part and subpart
        parts: Dict[int, Dict[str, List[str]]] = {}
        
        for section_id, section in self.sections.items():
            part = section.part
            subpart = section.subpart or ""
            
            if part not in parts:
                parts[part] = {}
            if subpart not in parts[part]:
                parts[part][subpart] = []
            
            parts[part][subpart].append(section_id)
        
        # Sort sections within each subpart
        for part in parts:
            for subpart in parts[part]:
                parts[part][subpart].sort()
        
        # Link subsections (e.g., 31.205-1, 31.205-2 are children of 31.205)
        for section_id, section in self.sections.items():
            if '-' in section_id:
                # This is a subsection
                parent_id = section_id.split('-')[0]
                if parent_id in self.sections:
                    self.sections[parent_id].child_sections.append(section_id)
                    section.parent_section = parent_id
        
        print(f"   ✅ Organized {len(parts)} parts")
    
    def generate_summaries(self, bedrock_client=None):
        """Generate AI summaries for sections (optional)"""
        
        if not bedrock_client:
            print("\n⏭️  Skipping AI summary generation (no Bedrock client)")
            return
        
        print("\n🤖 Generating AI summaries...")
        
        # Only generate for key sections to save costs
        key_sections = []
        for section_id, section in self.sections.items():
            # Prioritize: Part 31 (costs), Part 52 clauses, sections with many references
            if section.part in [31, 52] or len(section.references_in) > 3:
                key_sections.append(section_id)
        
        print(f"   Generating summaries for {len(key_sections)} key sections...")
        
        for i, section_id in enumerate(key_sections[:100]):  # Limit to 100
            section = self.sections[section_id]
            
            try:
                prompt = f"""Summarize this FAR section in 1-2 sentences for a government contractor:

{section.citation} - {section.title}

{section.full_text[:2000]}

Summary:"""

                response = bedrock_client.converse(
                    modelId="us.amazon.nova-pro-v1:0",
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                    inferenceConfig={"maxTokens": 100, "temperature": 0.2}
                )
                
                section.plain_summary = response['output']['message']['content'][0]['text'].strip()
                
                if (i + 1) % 20 == 0:
                    print(f"      {i + 1}/{len(key_sections)} summaries generated")
                    
            except Exception as e:
                print(f"      ⚠️ Error generating summary for {section_id}: {e}")
    
    def export_to_dict(self) -> Dict:
        """Export all sections to dictionary format"""
        return {
            section_id: section.to_dict() 
            for section_id, section in self.sections.items()
        }
    
    def save_sections(self, output_dir: str):
        """Save all sections as individual JSON files"""
        
        os.makedirs(output_dir, exist_ok=True)
        
        for section_id, section in self.sections.items():
            # Create path based on part
            part_dir = os.path.join(output_dir, f"part_{section.part}", "sections")
            os.makedirs(part_dir, exist_ok=True)
            
            # Save section
            section_file = os.path.join(part_dir, f"{section.section_number}.json")
            with open(section_file, 'w') as f:
                f.write(section.to_json())
        
        print(f"\n✅ Saved {len(self.sections)} sections to {output_dir}")


def parse_far_data(chunks_file: str, output_dir: str = "far_structured_v2") -> FARParser:
    """Main function to parse FAR data"""
    
    parser = FARParser()
    
    # Parse chunks
    parser.parse_chunks_file(chunks_file)
    
    # Build relationships
    parser.build_cross_references()
    parser.build_hierarchy()
    
    # Save sections
    parser.save_sections(output_dir)
    
    return parser


if __name__ == "__main__":
    import argparse
    
    arg_parser = argparse.ArgumentParser(description='Parse FAR data into structured sections')
    arg_parser.add_argument('--chunks-file', default='far_chunks.json', help='Input chunks file')
    arg_parser.add_argument('--output-dir', default='far_structured_v2', help='Output directory')
    
    args = arg_parser.parse_args()
    
    parser = parse_far_data(args.chunks_file, args.output_dir)
    
    print(f"\nTotal sections: {len(parser.sections)}")




