#!/usr/bin/env python3
"""
FAR Document Processor

Processes FAR (Federal Acquisition Regulation) PDF documents:
1. Extract text from PDFs
2. Parse sections, parts, and clauses
3. Chunk with intelligent boundaries (by section/clause)
4. Generate embeddings for indexing

Supports:
- FAR.pdf (main FAR document)
- Part 52 - Solicitation Provisions and Contract Clauses
- Part 53 - Forms
"""

import os
import re
import json
import hashlib
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, asdict
import PyPDF2
import io
from dotenv import load_dotenv

load_dotenv()


@dataclass
class FARChunk:
    """Represents a chunk of FAR content"""
    chunk_id: str
    text: str
    part: str  # e.g., "Part 31", "Part 52"
    subpart: Optional[str]  # e.g., "31.2", "52.2"
    section: Optional[str]  # e.g., "31.201-1", "52.212-4"
    title: str
    chunk_index: int
    total_chunks: int
    source_file: str
    page_start: int
    page_end: int
    clause_type: Optional[str]  # "provision", "clause", "regulation", "form"
    keywords: List[str]


class FARDocumentProcessor:
    """Process FAR PDF documents for RAG indexing"""
    
    # FAR section patterns
    PART_PATTERN = re.compile(r'(?:^|\n)(PART\s+(\d+)[A-Z]?\s*[-—–]\s*(.+?)(?=\n|$))', re.IGNORECASE)
    SUBPART_PATTERN = re.compile(r'(?:^|\n)(SUBPART\s+(\d+\.\d+)\s*[-—–]\s*(.+?)(?=\n|$))', re.IGNORECASE)
    SECTION_PATTERN = re.compile(r'(?:^|\n)((\d+\.\d+(?:-\d+)?)\s+(.+?)(?=\n|$))')
    CLAUSE_PATTERN = re.compile(r'(?:^|\n)(52\.(\d{3})-(\d+)\s+(.+?)(?=\n|$))')
    
    # Chunk size limits (in characters)
    MAX_CHUNK_SIZE = 2000
    MIN_CHUNK_SIZE = 200
    OVERLAP_SIZE = 200
    
    def __init__(self, source_dir: str = None):
        self.source_dir = source_dir or os.path.join(
            os.path.dirname(__file__), 
            '..', 
            'Rule and Regulation agent for FAR dataset'
        )
        self.chunks: List[FARChunk] = []
        
    def extract_text_from_pdf(self, pdf_path: str) -> Tuple[str, List[Tuple[int, str]]]:
        """
        Extract text from PDF with page tracking
        
        Returns:
            Tuple of (full_text, list of (page_num, page_text))
        """
        pages = []
        full_text = ""
        
        try:
            with open(pdf_path, 'rb') as f:
                pdf_reader = PyPDF2.PdfReader(f)
                
                for page_num, page in enumerate(pdf_reader.pages, 1):
                    page_text = page.extract_text() or ""
                    # Clean up text
                    page_text = self._clean_text(page_text)
                    pages.append((page_num, page_text))
                    full_text += page_text + "\n\n"
                    
            print(f"✓ Extracted {len(pages)} pages from {os.path.basename(pdf_path)}")
            return full_text, pages
            
        except Exception as e:
            print(f"✗ Error extracting PDF {pdf_path}: {e}")
            return "", []
    
    def _clean_text(self, text: str) -> str:
        """Clean and normalize text"""
        # Remove excessive whitespace
        text = re.sub(r'\s+', ' ', text)
        # Fix common OCR issues
        text = text.replace('ﬁ', 'fi').replace('ﬂ', 'fl')
        # Normalize dashes
        text = text.replace('–', '-').replace('—', '-')
        return text.strip()
    
    def parse_far_structure(self, text: str, source_file: str) -> List[Dict]:
        """
        Parse FAR document structure into sections
        
        Returns list of section dictionaries with:
        - part, subpart, section, title, text, start_pos, end_pos
        """
        sections = []
        
        # Determine document type
        if '52' in source_file.lower() or 'clause' in source_file.lower():
            doc_type = 'clauses'
        elif '53' in source_file.lower() or 'form' in source_file.lower():
            doc_type = 'forms'
        else:
            doc_type = 'regulation'
        
        # Find all parts
        part_matches = list(self.PART_PATTERN.finditer(text))
        
        if not part_matches:
            # Treat entire document as one section
            sections.append({
                'part': 'Unknown',
                'subpart': None,
                'section': None,
                'title': os.path.basename(source_file),
                'text': text,
                'start_pos': 0,
                'end_pos': len(text),
                'doc_type': doc_type
            })
            return sections
        
        # Process each part
        for i, part_match in enumerate(part_matches):
            part_num = part_match.group(2)
            part_title = part_match.group(3).strip()
            start_pos = part_match.start()
            
            # End position is start of next part or end of text
            end_pos = part_matches[i + 1].start() if i + 1 < len(part_matches) else len(text)
            
            part_text = text[start_pos:end_pos]
            
            # Find sections within this part
            section_matches = list(self.SECTION_PATTERN.finditer(part_text))
            
            if section_matches:
                for j, sec_match in enumerate(section_matches):
                    sec_num = sec_match.group(2)
                    sec_title = sec_match.group(3).strip()
                    sec_start = sec_match.start()
                    sec_end = section_matches[j + 1].start() if j + 1 < len(section_matches) else len(part_text)
                    
                    sections.append({
                        'part': f'Part {part_num}',
                        'subpart': self._extract_subpart(sec_num),
                        'section': sec_num,
                        'title': sec_title,
                        'text': part_text[sec_start:sec_end],
                        'start_pos': start_pos + sec_start,
                        'end_pos': start_pos + sec_end,
                        'doc_type': doc_type
                    })
            else:
                # No sections found, use entire part
                sections.append({
                    'part': f'Part {part_num}',
                    'subpart': None,
                    'section': None,
                    'title': part_title,
                    'text': part_text,
                    'start_pos': start_pos,
                    'end_pos': end_pos,
                    'doc_type': doc_type
                })
        
        print(f"✓ Parsed {len(sections)} sections from {os.path.basename(source_file)}")
        return sections
    
    def _extract_subpart(self, section_num: str) -> Optional[str]:
        """Extract subpart from section number (e.g., '31.201-1' -> '31.2')"""
        match = re.match(r'(\d+\.\d+)', section_num)
        return match.group(1) if match else None
    
    def chunk_section(self, section: Dict, source_file: str, page_mapping: List[Tuple[int, str]]) -> List[FARChunk]:
        """
        Chunk a section into appropriately sized pieces
        
        Uses intelligent chunking:
        - Split on paragraph boundaries
        - Maintain context with overlap
        - Preserve clause/section references
        """
        chunks = []
        text = section['text']
        
        if len(text) <= self.MAX_CHUNK_SIZE:
            # Small enough to be one chunk
            chunk = self._create_chunk(
                text=text,
                section=section,
                source_file=source_file,
                chunk_index=0,
                total_chunks=1,
                page_mapping=page_mapping,
                start_pos=section['start_pos']
            )
            return [chunk]
        
        # Split on paragraph boundaries
        paragraphs = re.split(r'\n\s*\n|\n(?=\([a-z]\)|\(\d+\))', text)
        
        current_chunk = ""
        chunk_start_pos = section['start_pos']
        chunk_list = []
        
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
                
            if len(current_chunk) + len(para) <= self.MAX_CHUNK_SIZE:
                current_chunk += ("\n\n" if current_chunk else "") + para
            else:
                if current_chunk:
                    chunk_list.append((current_chunk, chunk_start_pos))
                current_chunk = para
                chunk_start_pos = section['start_pos'] + text.find(para)
        
        if current_chunk:
            chunk_list.append((current_chunk, chunk_start_pos))
        
        # Create FARChunk objects
        total_chunks = len(chunk_list)
        for i, (chunk_text, start_pos) in enumerate(chunk_list):
            chunk = self._create_chunk(
                text=chunk_text,
                section=section,
                source_file=source_file,
                chunk_index=i,
                total_chunks=total_chunks,
                page_mapping=page_mapping,
                start_pos=start_pos
            )
            chunks.append(chunk)
        
        return chunks
    
    def _create_chunk(self, text: str, section: Dict, source_file: str,
                      chunk_index: int, total_chunks: int,
                      page_mapping: List[Tuple[int, str]], start_pos: int) -> FARChunk:
        """Create a FARChunk with all metadata"""
        
        # Find page numbers
        page_start, page_end = self._find_page_range(text, page_mapping)
        
        # Generate unique chunk ID
        chunk_id = hashlib.md5(
            f"{source_file}:{section['part']}:{section.get('section', '')}:{chunk_index}".encode()
        ).hexdigest()[:16]
        
        # Extract keywords
        keywords = self._extract_keywords(text, section)
        
        # Determine clause type
        clause_type = self._determine_clause_type(section, source_file)
        
        return FARChunk(
            chunk_id=chunk_id,
            text=text,
            part=section['part'],
            subpart=section.get('subpart'),
            section=section.get('section'),
            title=section['title'],
            chunk_index=chunk_index,
            total_chunks=total_chunks,
            source_file=os.path.basename(source_file),
            page_start=page_start,
            page_end=page_end,
            clause_type=clause_type,
            keywords=keywords
        )
    
    def _find_page_range(self, text: str, page_mapping: List[Tuple[int, str]]) -> Tuple[int, int]:
        """Find the page range for a chunk of text"""
        if not page_mapping:
            return (1, 1)
        
        text_sample = text[:100]
        page_start = page_end = 1
        
        for page_num, page_text in page_mapping:
            if text_sample in page_text:
                page_start = page_num
                break
        
        text_end_sample = text[-100:]
        for page_num, page_text in page_mapping:
            if text_end_sample in page_text:
                page_end = page_num
                break
        
        return (page_start, max(page_start, page_end))
    
    def _extract_keywords(self, text: str, section: Dict) -> List[str]:
        """Extract relevant keywords for search"""
        keywords = []
        
        # Add section identifiers
        if section.get('part'):
            keywords.append(section['part'].lower())
        if section.get('section'):
            keywords.append(section['section'])
        
        # FAR-specific keywords
        far_terms = [
            'allowable', 'unallowable', 'cost', 'pricing', 'contract',
            'clause', 'provision', 'subcontract', 'audit', 'compliance',
            'indirect', 'direct', 'labor', 'material', 'overhead',
            'G&A', 'fringe', 'travel', 'consultant', 'disclosure',
            'certification', 'representation', 'termination', 'modification',
            'change order', 'claim', 'dispute', 'protest', 'debarment',
            'suspension', 'responsibility', 'capability', 'past performance',
            'small business', 'subcontracting plan', 'DCAA', 'DCMA', 'CPSR',
            'CAS', 'TINA', 'defective pricing', 'cost accounting standards'
        ]
        
        text_lower = text.lower()
        for term in far_terms:
            if term.lower() in text_lower:
                keywords.append(term)
        
        return list(set(keywords))[:20]  # Limit to 20 keywords
    
    def _determine_clause_type(self, section: Dict, source_file: str) -> str:
        """Determine the type of FAR content"""
        if '52' in source_file or 'clause' in source_file.lower():
            if section.get('section', '').startswith('52.2'):
                return 'provision'  # 52.2xx are provisions
            return 'clause'
        elif '53' in source_file or 'form' in source_file.lower():
            return 'form'
        elif section.get('part', '').lower().startswith('part 31'):
            return 'cost_principle'
        return 'regulation'
    
    def process_all_documents(self) -> List[FARChunk]:
        """Process all FAR documents in the source directory"""
        self.chunks = []
        
        # Find all PDF files
        pdf_files = []
        for f in os.listdir(self.source_dir):
            if f.endswith('.pdf'):
                pdf_files.append(os.path.join(self.source_dir, f))
        
        if not pdf_files:
            print(f"No PDF files found in {self.source_dir}")
            return []
        
        print(f"\n📚 Processing {len(pdf_files)} FAR documents...")
        print("=" * 60)
        
        for pdf_path in pdf_files:
            print(f"\n📄 Processing: {os.path.basename(pdf_path)}")
            
            # Extract text
            full_text, pages = self.extract_text_from_pdf(pdf_path)
            if not full_text:
                continue
            
            # Parse structure
            sections = self.parse_far_structure(full_text, pdf_path)
            
            # Chunk each section
            for section in sections:
                section_chunks = self.chunk_section(section, pdf_path, pages)
                self.chunks.extend(section_chunks)
            
            print(f"   → Generated {len([c for c in self.chunks if c.source_file == os.path.basename(pdf_path)])} chunks")
        
        print("\n" + "=" * 60)
        print(f"✅ Total: {len(self.chunks)} chunks from {len(pdf_files)} documents")
        
        return self.chunks
    
    def export_chunks(self, output_path: str = None) -> str:
        """Export chunks to JSON for indexing"""
        if output_path is None:
            output_path = os.path.join(
                os.path.dirname(__file__),
                'far_chunks.json'
            )
        
        chunks_data = [asdict(chunk) for chunk in self.chunks]
        
        with open(output_path, 'w') as f:
            json.dump(chunks_data, f, indent=2)
        
        print(f"\n💾 Exported {len(chunks_data)} chunks to {output_path}")
        return output_path
    
    def get_stats(self) -> Dict:
        """Get processing statistics"""
        if not self.chunks:
            return {}
        
        parts = {}
        clause_types = {}
        
        for chunk in self.chunks:
            # Count by part
            part = chunk.part
            parts[part] = parts.get(part, 0) + 1
            
            # Count by clause type
            ctype = chunk.clause_type or 'unknown'
            clause_types[ctype] = clause_types.get(ctype, 0) + 1
        
        return {
            'total_chunks': len(self.chunks),
            'chunks_by_part': parts,
            'chunks_by_type': clause_types,
            'avg_chunk_length': sum(len(c.text) for c in self.chunks) // len(self.chunks),
            'source_files': list(set(c.source_file for c in self.chunks))
        }


def main():
    """Main entry point for processing FAR documents"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Process FAR documents for RAG indexing')
    parser.add_argument('--source-dir', type=str, help='Directory containing FAR PDFs')
    parser.add_argument('--output', type=str, help='Output JSON file path')
    
    args = parser.parse_args()
    
    processor = FARDocumentProcessor(source_dir=args.source_dir)
    chunks = processor.process_all_documents()
    
    if chunks:
        output_path = processor.export_chunks(args.output)
        
        # Print stats
        stats = processor.get_stats()
        print("\n📊 Processing Statistics:")
        print(f"   Total chunks: {stats['total_chunks']}")
        print(f"   Average chunk length: {stats['avg_chunk_length']} chars")
        print(f"   Source files: {', '.join(stats['source_files'])}")
        print("\n   Chunks by Part:")
        for part, count in sorted(stats['chunks_by_part'].items()):
            print(f"     {part}: {count}")
        print("\n   Chunks by Type:")
        for ctype, count in stats['chunks_by_type'].items():
            print(f"     {ctype}: {count}")


if __name__ == "__main__":
    main()






