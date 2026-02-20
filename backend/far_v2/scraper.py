#!/usr/bin/env python3
"""
FAR Web Scraper v2

Scrapes FAR content directly from https://www.acquisition.gov
using the DITA-based structure of the pages.

The FAR pages use article elements with IDs like:
- FAR_2_000 (section 2.000)
- FAR_Subpart_2_1 (subpart 2.1)
- FAR_2_101 (section 2.101)
"""

import os
import re
import json
import time
import requests
from bs4 import BeautifulSoup
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field, asdict

BASE_URL = "https://www.acquisition.gov"
FAR_INDEX_URL = f"{BASE_URL}/browse/index/far"


@dataclass
class ScrapedSection:
    """A scraped FAR section"""
    section_number: str
    title: str
    url: str
    anchor_id: str
    content: str
    part: int
    subpart: str
    subpart_title: str = ""
    
    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class ScrapedSubpart:
    """A scraped FAR subpart"""
    subpart_number: str
    title: str
    anchor_id: str
    part: int
    sections: List[ScrapedSection] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        d = asdict(self)
        d['sections'] = [s.to_dict() for s in self.sections]
        return d


@dataclass
class ScrapedPart:
    """A scraped FAR part"""
    part_number: int
    title: str
    url: str
    subparts: List[ScrapedSubpart] = field(default_factory=list)
    direct_sections: List[ScrapedSection] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            'part_number': self.part_number,
            'title': self.title,
            'url': self.url,
            'subparts': [sp.to_dict() for sp in self.subparts],
            'direct_sections': [s.to_dict() for s in self.direct_sections]
        }
    
    def get_all_sections(self) -> List[ScrapedSection]:
        """Get all sections including from subparts"""
        all_sections = list(self.direct_sections)
        for subpart in self.subparts:
            all_sections.extend(subpart.sections)
        return all_sections


class FARScraper:
    """Scrape FAR content from acquisition.gov"""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        self.parts: Dict[int, ScrapedPart] = {}
        self.all_sections: List[ScrapedSection] = []
        
    def get_page(self, url: str, retries: int = 3) -> Optional[BeautifulSoup]:
        """Fetch and parse a page"""
        for attempt in range(retries):
            try:
                response = self.session.get(url, timeout=30)
                response.raise_for_status()
                return BeautifulSoup(response.text, 'html.parser')
            except Exception as e:
                print(f"   ⚠️ Attempt {attempt + 1} failed for {url}: {e}")
                time.sleep(2 ** attempt)
        return None
    
    def scrape_index(self) -> List[Dict]:
        """Scrape the main FAR index to get all parts"""
        print(f"\n📖 Scraping FAR index from {FAR_INDEX_URL}")
        
        soup = self.get_page(FAR_INDEX_URL)
        if not soup:
            print("❌ Failed to fetch FAR index")
            return []
        
        parts_info = []
        
        # Find part links - they have format /far/part-X
        for link in soup.find_all('a', href=re.compile(r'/far/part-\d+$')):
            href = link.get('href', '')
            match = re.search(r'/far/part-(\d+)$', href)
            if match:
                part_num = int(match.group(1))
                title = link.get_text(strip=True)
                url = f"{BASE_URL}{href}"
                
                # Skip duplicates
                if not any(p['part_number'] == part_num for p in parts_info):
                    parts_info.append({
                        'part_number': part_num,
                        'title': title or f"Part {part_num}",
                        'url': url
                    })
        
        parts_info.sort(key=lambda x: x['part_number'])
        print(f"   Found {len(parts_info)} FAR parts")
        
        return parts_info
    
    def parse_section_number(self, element_id: str) -> Optional[str]:
        """
        Parse section number from element ID.
        
        FAR_2_101 -> 2.101
        FAR_31_205_6 -> 31.205-6
        FAR_52_212_4 -> 52.212-4
        """
        # Remove FAR_ prefix
        id_part = element_id.replace('FAR_', '')
        
        # Match section patterns
        # Simple: 2_101 -> 2.101
        match = re.match(r'^(\d+)_(\d+)$', id_part)
        if match:
            return f"{match.group(1)}.{match.group(2)}"
        
        # With subsection: 31_205_6 -> 31.205-6
        match = re.match(r'^(\d+)_(\d+)_(\d+)$', id_part)
        if match:
            return f"{match.group(1)}.{match.group(2)}-{match.group(3)}"
        
        return None
    
    def parse_subpart_number(self, element_id: str) -> Optional[str]:
        """
        Parse subpart number from element ID.
        
        FAR_Subpart_2_1 -> 2.1
        FAR_Subpart_31_2 -> 31.2
        """
        match = re.search(r'Subpart_(\d+)_(\d+)', element_id)
        if match:
            return f"{match.group(1)}.{match.group(2)}"
        return None
    
    def scrape_part(self, part_num: int, part_title: str = "") -> Optional[ScrapedPart]:
        """Scrape a single FAR part page"""
        url = f"{BASE_URL}/far/part-{part_num}"
        print(f"\n📄 Scraping Part {part_num}: {part_title[:50]}...")
        
        soup = self.get_page(url)
        if not soup:
            print(f"   ❌ Failed to fetch Part {part_num}")
            return None
        
        # Get the actual part title from h1
        h1 = soup.find('h1', string=re.compile(rf'Part\s+{part_num}', re.IGNORECASE))
        if h1:
            part_title = h1.get_text(strip=True)
            # Clean up title - remove "Part X -" prefix
            part_title = re.sub(r'^Part\s+\d+\s*[-–—]?\s*', '', part_title)
        
        part = ScrapedPart(
            part_number=part_num,
            title=part_title or f"Part {part_num}",
            url=url
        )
        
        # Find all article elements with FAR IDs
        # Sections: FAR_X_XXX (e.g., FAR_2_101)
        # Subparts: FAR_Subpart_X_X (e.g., FAR_Subpart_2_1)
        
        subparts_dict: Dict[str, ScrapedSubpart] = {}
        current_subpart_num = None
        
        # Find subpart articles first
        for article in soup.find_all('article', id=re.compile(r'^FAR_Subpart_\d+_\d+')):
            element_id = article.get('id', '')
            subpart_num = self.parse_subpart_number(element_id)
            
            if subpart_num:
                # Get title from heading
                heading = article.find(['h2', 'h3'])
                title = heading.get_text(strip=True) if heading else f"Subpart {subpart_num}"
                title = re.sub(r'^Subpart\s+[\d.]+\s*[-–—]?\s*', '', title)
                
                subparts_dict[subpart_num] = ScrapedSubpart(
                    subpart_number=subpart_num,
                    title=title,
                    anchor_id=element_id,
                    part=part_num
                )
        
        # Find section articles
        for article in soup.find_all('article', id=re.compile(rf'^FAR_{part_num}_\d+')):
            element_id = article.get('id', '')
            section_num = self.parse_section_number(element_id)
            
            if not section_num:
                continue
            
            # Get title from heading
            heading = article.find(['h2', 'h3'])
            title = heading.get_text(strip=True) if heading else f"Section {section_num}"
            # Remove section number from title
            title = re.sub(r'^[\d\.-]+\s*', '', title)
            
            # Get content
            content = article.get_text(separator='\n', strip=True)
            
            # Determine subpart
            if '.' in section_num:
                parts = section_num.split('.')
                # For 31.205-6, the subpart is 31.2
                subpart_digit = parts[1][0] if len(parts[1]) > 0 else '0'
                subpart_num = f"{parts[0]}.{subpart_digit}"
            else:
                subpart_num = f"{part_num}.0"
            
            section = ScrapedSection(
                section_number=section_num,
                title=title,
                url=f"{url}#{element_id}",
                anchor_id=element_id,
                content=content,
                part=part_num,
                subpart=subpart_num,
                subpart_title=subparts_dict.get(subpart_num, ScrapedSubpart("", "", "", 0)).title
            )
            
            # Add to appropriate subpart
            if subpart_num in subparts_dict:
                subparts_dict[subpart_num].sections.append(section)
            else:
                part.direct_sections.append(section)
        
        # Sort subparts and their sections
        part.subparts = sorted(subparts_dict.values(), key=lambda x: x.subpart_number)
        for subpart in part.subparts:
            subpart.sections.sort(key=lambda x: x.section_number)
        part.direct_sections.sort(key=lambda x: x.section_number)
        
        total_sections = sum(len(sp.sections) for sp in part.subparts) + len(part.direct_sections)
        print(f"   ✅ Extracted {len(part.subparts)} subparts, {total_sections} sections")
        
        return part
    
    def scrape_all_parts(self, parts_to_scrape: List[int] = None):
        """Scrape all FAR parts"""
        
        parts_info = self.scrape_index()
        
        if parts_to_scrape:
            parts_info = [p for p in parts_info if p['part_number'] in parts_to_scrape]
        
        print(f"\n{'='*60}")
        print(f"🚀 Scraping {len(parts_info)} FAR parts")
        print(f"{'='*60}")
        
        for part_info in parts_info:
            part = self.scrape_part(part_info['part_number'], part_info['title'])
            if part:
                self.parts[part.part_number] = part
                self.all_sections.extend(part.get_all_sections())
            
            time.sleep(0.3)  # Be nice to the server
        
        return self.parts
    
    def save_results(self, output_file: str = "far_scraped.json"):
        """Save scraped data to JSON"""
        
        data = {
            'source': 'https://www.acquisition.gov/browse/index/far',
            'scraped_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'total_parts': len(self.parts),
            'total_sections': len(self.all_sections),
            'parts': [p.to_dict() for p in sorted(self.parts.values(), key=lambda x: x.part_number)]
        }
        
        with open(output_file, 'w') as f:
            json.dump(data, f, indent=2)
        
        print(f"\n✅ Saved to {output_file}")
        return output_file
    
    def export_flat_chunks(self, output_file: str = "far_chunks_scraped.json") -> List[Dict]:
        """Export as flat chunks for indexing"""
        
        chunks = []
        
        for part in sorted(self.parts.values(), key=lambda x: x.part_number):
            for section in part.get_all_sections():
                if section.content:
                    chunk = {
                        'chunk_id': f"far-{section.section_number}",
                        'text': section.content,
                        'part': f"Part {part.part_number}",
                        'part_num': part.part_number,
                        'part_title': part.title,
                        'subpart': section.subpart,
                        'subpart_title': section.subpart_title,
                        'section': section.section_number,
                        'title': section.title,
                        'url': section.url,
                        'anchor_id': section.anchor_id,
                        'source': 'acquisition.gov'
                    }
                    chunks.append(chunk)
        
        with open(output_file, 'w') as f:
            json.dump(chunks, f, indent=2)
        
        print(f"✅ Exported {len(chunks)} chunks to {output_file}")
        return chunks


def scrape_far(parts: List[int] = None, 
               output_file: str = "far_scraped.json") -> FARScraper:
    """Main function to scrape FAR"""
    
    scraper = FARScraper()
    scraper.scrape_all_parts(parts)
    scraper.save_results(output_file)
    
    return scraper


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Scrape FAR from acquisition.gov')
    parser.add_argument('--parts', nargs='+', type=int, help='Specific parts to scrape')
    parser.add_argument('--output', default='far_scraped.json', help='Output file')
    parser.add_argument('--export-chunks', action='store_true', help='Also export flat chunks')
    
    args = parser.parse_args()
    
    scraper = scrape_far(
        parts=args.parts,
        output_file=args.output
    )
    
    if args.export_chunks:
        scraper.export_flat_chunks()
    
    # Print summary
    print(f"\n{'='*60}")
    print("📊 SCRAPING SUMMARY")
    print(f"{'='*60}")
    print(f"Parts scraped: {len(scraper.parts)}")
    print(f"Total sections: {len(scraper.all_sections)}")
    
    for part in sorted(scraper.parts.values(), key=lambda x: x.part_number):
        section_count = len(part.get_all_sections())
        print(f"  Part {part.part_number}: {part.title[:40]}... ({section_count} sections)")




