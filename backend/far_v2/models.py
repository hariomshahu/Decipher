"""
FAR Data Models

Structured representation of FAR sections with hierarchy, cross-references, and URLs.
"""

from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional
from datetime import date
import json
import re


@dataclass
class FARReference:
    """A reference to another FAR section or clause"""
    id: str                          # e.g., "52.202-1", "31.205-6"
    type: str                        # "clause", "section", "part", "subpart"
    context: str                     # e.g., "as prescribed in", "see also"
    
    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class FARSection:
    """
    A complete FAR section with all metadata.
    
    This is the core data structure for the hybrid FAR agent.
    """
    # Identification (required fields first)
    id: str                          # Unique ID: "far-2.201"
    section_number: str              # e.g., "2.201", "31.205-6"
    citation: str                    # e.g., "FAR 2.201"
    title: str                       # Section title
    
    # Hierarchy
    part: int                        # Part number (1-53)
    part_title: str                  # e.g., "Definitions of Words and Terms"
    full_text: str                   # Complete section text (required)
    
    # Optional hierarchy fields (with defaults)
    subpart: Optional[str] = None    # e.g., "2.2"
    subpart_title: Optional[str] = None  # e.g., "Definitions Clause"
    parent_section: Optional[str] = None  # For subsections
    child_sections: List[str] = field(default_factory=list)
    
    # Content
    plain_summary: Optional[str] = None  # AI-generated summary
    
    # URLs (for source links)
    official_url: str = ""           # https://www.acquisition.gov/far/2.201
    part_url: str = ""               # https://www.acquisition.gov/far/part-2
    
    # Cross-references
    references_out: List[FARReference] = field(default_factory=list)  # What this section references
    references_in: List[FARReference] = field(default_factory=list)   # What references this section
    
    # Search metadata
    keywords: List[str] = field(default_factory=list)
    
    # Version info
    effective_date: str = "2025-10-01"
    fac_number: str = "2025-06"
    
    # Storage
    s3_path: str = ""
    
    def __post_init__(self):
        """Generate derived fields"""
        if not self.id:
            self.id = f"far-{self.section_number}"
        if not self.citation:
            self.citation = f"FAR {self.section_number}"
        if not self.official_url:
            self.official_url = f"https://www.acquisition.gov/far/{self.section_number}"
        if not self.part_url:
            self.part_url = f"https://www.acquisition.gov/far/part-{self.part}"
        if not self.s3_path:
            self.s3_path = f"far/parts/part_{self.part}/sections/{self.section_number}.json"
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization"""
        return {
            "id": self.id,
            "section_number": self.section_number,
            "citation": self.citation,
            "title": self.title,
            "hierarchy": {
                "part": self.part,
                "part_title": self.part_title,
                "subpart": self.subpart,
                "subpart_title": self.subpart_title,
                "parent_section": self.parent_section,
                "child_sections": self.child_sections
            },
            "content": {
                "full_text": self.full_text,
                "plain_summary": self.plain_summary
            },
            "urls": {
                "official": self.official_url,
                "part": self.part_url
            },
            "references": {
                "outgoing": [r.to_dict() for r in self.references_out],
                "incoming": [r.to_dict() for r in self.references_in]
            },
            "keywords": self.keywords,
            "metadata": {
                "effective_date": self.effective_date,
                "fac_number": self.fac_number,
                "s3_path": self.s3_path
            }
        }
    
    def to_json(self) -> str:
        """Convert to JSON string"""
        return json.dumps(self.to_dict(), indent=2)
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'FARSection':
        """Create from dictionary"""
        hierarchy = data.get('hierarchy', {})
        content = data.get('content', {})
        urls = data.get('urls', {})
        refs = data.get('references', {})
        meta = data.get('metadata', {})
        
        return cls(
            id=data.get('id', ''),
            section_number=data.get('section_number', ''),
            citation=data.get('citation', ''),
            title=data.get('title', ''),
            part=hierarchy.get('part', 0),
            part_title=hierarchy.get('part_title', ''),
            full_text=content.get('full_text', ''),
            subpart=hierarchy.get('subpart'),
            subpart_title=hierarchy.get('subpart_title'),
            parent_section=hierarchy.get('parent_section'),
            child_sections=hierarchy.get('child_sections', []),
            plain_summary=content.get('plain_summary'),
            official_url=urls.get('official', ''),
            part_url=urls.get('part', ''),
            references_out=[FARReference(**r) for r in refs.get('outgoing', [])],
            references_in=[FARReference(**r) for r in refs.get('incoming', [])],
            keywords=data.get('keywords', []),
            effective_date=meta.get('effective_date', ''),
            fac_number=meta.get('fac_number', ''),
            s3_path=meta.get('s3_path', '')
        )
    
    def extract_references(self) -> List[FARReference]:
        """Extract cross-references from section text"""
        refs = []
        text = self.full_text
        
        # Pattern for clause references: 52.XXX-X
        clause_pattern = r'(?:clause\s+(?:at\s+)?)?(\d{2}\.\d{3}-\d+)'
        for match in re.finditer(clause_pattern, text, re.IGNORECASE):
            clause_id = match.group(1)
            # Get surrounding context
            start = max(0, match.start() - 30)
            end = min(len(text), match.end() + 30)
            context = text[start:end].strip()
            
            refs.append(FARReference(
                id=clause_id,
                type="clause",
                context=context
            ))
        
        # Pattern for section references: X.XXX or XX.XXX
        section_pattern = r'(?:section\s+)?(\d{1,2}\.\d{3})(?!\d)'
        for match in re.finditer(section_pattern, text, re.IGNORECASE):
            section_id = match.group(1)
            # Skip if it's this section or a clause
            if section_id == self.section_number or '.' not in section_id:
                continue
            
            start = max(0, match.start() - 30)
            end = min(len(text), match.end() + 30)
            context = text[start:end].strip()
            
            refs.append(FARReference(
                id=section_id,
                type="section",
                context=context
            ))
        
        # Pattern for part references
        part_pattern = r'(?:part\s+)(\d{1,2})(?!\d)'
        for match in re.finditer(part_pattern, text, re.IGNORECASE):
            part_num = match.group(1)
            if int(part_num) != self.part:  # Skip self-references
                refs.append(FARReference(
                    id=f"part-{part_num}",
                    type="part",
                    context=f"Part {part_num}"
                ))
        
        return refs
    
    def extract_keywords(self) -> List[str]:
        """Extract keywords from section text"""
        # Common FAR keywords to look for
        far_keywords = [
            "allowable", "unallowable", "cost", "price", "contract",
            "contractor", "subcontract", "small business", "competition",
            "sole source", "negotiation", "sealed bid", "proposal",
            "evaluation", "award", "protest", "claim", "dispute",
            "termination", "modification", "change order", "delivery",
            "inspection", "acceptance", "payment", "invoice", "audit",
            "record", "disclosure", "certification", "representation",
            "clause", "provision", "solicitation", "commercial item",
            "simplified acquisition", "threshold", "labor", "wage",
            "safety", "environment", "security", "classified",
            "government property", "intellectual property", "patent",
            "data rights", "warranty", "indemnification", "insurance"
        ]
        
        text_lower = self.full_text.lower()
        found_keywords = []
        
        for keyword in far_keywords:
            if keyword in text_lower:
                found_keywords.append(keyword)
        
        # Also add section-specific terms from title
        title_words = self.title.lower().split()
        for word in title_words:
            if len(word) > 3 and word not in ['the', 'and', 'for', 'with']:
                if word not in found_keywords:
                    found_keywords.append(word)
        
        return found_keywords[:20]  # Limit keywords


# Official FAR Part titles
FAR_PART_TITLES = {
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




