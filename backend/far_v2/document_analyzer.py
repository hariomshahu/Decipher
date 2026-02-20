"""
Enhanced Document Analyzer

Systematically extracts and analyzes ALL FAR clauses from documents.
"""

import re
import json
from typing import Dict, List, Set, Tuple
from .retrieval import FARHybridRetrieval
from .models import FARSection


class FARDocumentAnalyzer:
    """Enhanced document analyzer that systematically extracts all FAR clauses"""
    
    def __init__(self, retrieval: FARHybridRetrieval):
        self.retrieval = retrieval
    
    def extract_far_references(self, document_text: str) -> Dict:
        """
        Extract ALL FAR references from document text.
        
        Returns:
            {
                'clauses': List[str],  # All FAR 52.XXX-X clauses
                'sections': List[str],  # All other FAR sections (X.XXX)
                'parts': List[int],     # FAR Parts mentioned
                'dfars_clauses': List[str]  # DFARS clauses
            }
        """
        
        clauses = set()
        sections = set()
        parts = set()
        dfars_clauses = set()
        
        # Pattern for FAR clauses: 52.XXX-X
        clause_pattern = r'(?:FAR\s+)?52\.(\d{3})-(\d+)'
        for match in re.finditer(clause_pattern, document_text, re.IGNORECASE):
            clause = f"52.{match.group(1)}-{match.group(2)}"
            clauses.add(clause)
        
        # Pattern for FAR sections: X.XXX or XX.XXX (not starting with 52)
        section_pattern = r'(?:FAR\s+)?(\d{1,2})\.(\d{3})(?:-(\d+))?'
        for match in re.finditer(section_pattern, document_text, re.IGNORECASE):
            part_num = int(match.group(1))
            subpart = match.group(2)
            subsection = match.group(3)
            
            # Skip if it's a clause (Part 52)
            if part_num == 52:
                continue
            
            if subsection:
                section = f"{part_num}.{subpart}-{subsection}"
            else:
                section = f"{part_num}.{subpart}"
            
            sections.add(section)
            parts.add(part_num)
        
        # Pattern for Part references
        part_pattern = r'(?:FAR\s+)?Part\s+(\d{1,2})'
        for match in re.finditer(part_pattern, document_text, re.IGNORECASE):
            parts.add(int(match.group(1)))
        
        # Pattern for DFARS clauses: 252.XXX-XXXX
        dfars_pattern = r'(?:DFARS\s+)?252\.(\d{3})-(\d{4})'
        for match in re.finditer(dfars_pattern, document_text, re.IGNORECASE):
            clause = f"252.{match.group(1)}-{match.group(2)}"
            dfars_clauses.add(clause)
        
        return {
            'clauses': sorted(list(clauses)),
            'sections': sorted(list(sections)),
            'parts': sorted(list(parts)),
            'dfars_clauses': sorted(list(dfars_clauses))
        }
    
    def get_clause_details(self, clause_number: str) -> Dict:
        """Get details for a specific FAR clause (optimized - uses in-memory lookup)"""
        
        # First check in-memory lookup (fast)
        if hasattr(self.retrieval.storage, 'sections_lookup') and clause_number in self.retrieval.storage.sections_lookup:
            section_info = self.retrieval.storage.sections_lookup[clause_number]
            return {
                'clause': clause_number,
                'title': section_info.get('title', f'FAR {clause_number}'),
                'url': section_info.get('url', f'https://www.acquisition.gov/far/{clause_number}'),
                'content': '',  # Don't load full content here
                'found': True
            }
        
        # Fallback: try S3 (slower)
        section = self.retrieval.storage.get_section(clause_number)
        
        if section:
            return {
                'clause': clause_number,
                'title': section.title,
                'url': section.official_url,
                'content': '',  # Don't load full content
                'found': True
            }
        else:
            return {
                'clause': clause_number,
                'title': f'FAR {clause_number}',
                'url': f'https://www.acquisition.gov/far/{clause_number}',
                'content': '',
                'found': False
            }
    
    def analyze_document_comprehensive(self, document_text: str) -> Dict:
        """
        Comprehensive document analysis that:
        1. Extracts ALL FAR references
        2. Gets details for each
        3. Identifies compliance requirements
        4. Checks for missing requirements
        """
        
        print("\n🔍 Starting comprehensive document analysis...")
        
        # Step 1: Extract all references
        references = self.extract_far_references(document_text)
        
        print(f"   Found {len(references['clauses'])} FAR clauses")
        print(f"   Found {len(references['sections'])} FAR sections")
        print(f"   Found {len(references['parts'])} FAR parts")
        print(f"   Found {len(references['dfars_clauses'])} DFARS clauses")
        
        # Step 2: Get details for each clause (optimized - only get titles, not full content)
        clause_details = []
        print(f"   Fetching clause details...")
        for i, clause in enumerate(references['clauses'], 1):
            if i % 20 == 0:
                print(f"      Progress: {i}/{len(references['clauses'])}")
            # Optimize: only get title and URL, not full content
            section = self.retrieval.storage.get_section(clause)
            if section:
                clause_details.append({
                    'clause': clause,
                    'title': section.title,
                    'url': section.official_url,
                    'content': '',  # Don't load full content here
                    'found': True
                })
            else:
                clause_details.append({
                    'clause': clause,
                    'title': f'FAR {clause}',
                    'url': f'https://www.acquisition.gov/far/{clause}',
                    'content': '',
                    'found': False
                })
        print(f"   ✅ Fetched details for {len(clause_details)} clauses")
        
        # Step 3: Identify contract type and key requirements
        contract_type = self._identify_contract_type(document_text)
        key_requirements = self._extract_key_requirements(document_text, clause_details)
        
        # Step 4: Check for common missing requirements
        missing_requirements = self._identify_missing_requirements(
            document_text, 
            clause_details,
            contract_type
        )
        
        return {
            'total_clauses_found': len(references['clauses']),
            'total_sections_found': len(references['sections']),
            'contract_type': contract_type,
            'clauses': clause_details,
            'sections': references['sections'],
            'parts': references['parts'],
            'dfars_clauses': references['dfars_clauses'],
            'key_requirements': key_requirements,
            'missing_requirements': missing_requirements,
            'compliance_summary': {
                'clauses_identified': len(references['clauses']),
                'clauses_with_details': sum(1 for c in clause_details if c['found']),
                'potential_missing': len(missing_requirements)
            }
        }
    
    def _identify_contract_type(self, document_text: str) -> str:
        """Identify the contract type from document text"""
        
        text_lower = document_text.lower()
        
        if 'cost-plus-fixed-fee' in text_lower or 'cost plus fixed fee' in text_lower:
            return 'Cost Plus Fixed Fee'
        elif 'cost-plus-incentive-fee' in text_lower or 'cost plus incentive fee' in text_lower:
            return 'Cost Plus Incentive Fee'
        elif 'fixed-price' in text_lower or 'firm fixed price' in text_lower:
            return 'Fixed Price'
        elif 'time and materials' in text_lower or 't&m' in text_lower:
            return 'Time and Materials'
        elif 'labor hour' in text_lower:
            return 'Labor Hour'
        else:
            return 'Unknown'
    
    def _extract_key_requirements(self, document_text: str, clause_details: List[Dict]) -> Dict:
        """Extract key compliance requirements from document"""
        
        requirements = {
            'reporting': [],
            'certifications': [],
            'deliverables': [],
            'deadlines': [],
            'approvals_required': []
        }
        
        # Look for common requirement patterns
        text_lower = document_text.lower()
        
        # Reporting requirements
        if 'invoice' in text_lower:
            requirements['reporting'].append('Monthly invoice submission required')
        if 'subcontract report' in text_lower or 'isr' in text_lower or 'ssr' in text_lower:
            requirements['reporting'].append('Subcontract reporting (ISR/SSR) required')
        
        # Certifications
        if 'certify' in text_lower or 'certification' in text_lower:
            requirements['certifications'].append('Various certifications required')
        
        # Deadlines
        deadline_pattern = r'(\d+)\s+(?:business\s+)?days?'
        deadlines = re.findall(deadline_pattern, text_lower)
        if deadlines:
            requirements['deadlines'] = [f"{d} days notice/response required" for d in set(deadlines[:5])]
        
        return requirements
    
    def _identify_missing_requirements(self, 
                                      document_text: str,
                                      clause_details: List[Dict],
                                      contract_type: str) -> List[Dict]:
        """Identify potentially missing requirements based on contract type"""
        
        missing = []
        text_lower = document_text.lower()
        found_clauses = {c['clause'] for c in clause_details}
        
        # For cost-reimbursement contracts, check for required clauses
        if 'cost' in contract_type.lower():
            required_clauses = [
                ('52.216-7', 'Allowable Cost and Payment', 'Required for all cost-reimbursement contracts'),
                ('52.216-8', 'Fixed Fee', 'Required for cost-plus-fixed-fee contracts'),
                ('52.232-20', 'Limitation of Cost', 'Required for cost-reimbursement contracts to prevent cost overruns'),
            ]
            
            for req_clause, title, reason in required_clauses:
                if req_clause not in found_clauses:
                    missing.append({
                        'type': 'clause',
                        'reference': req_clause,
                        'requirement': title,
                        'reason': reason,
                        'severity': 'high',
                        'impact': 'Contract may not properly define cost reimbursement terms'
                    })
        
        # For fixed-price contracts
        elif 'fixed' in contract_type.lower() and 'cost' not in contract_type.lower():
            required_clauses = [
                ('52.232-1', 'Payments', 'Required for fixed-price contracts'),
                ('52.243-1', 'Changes - Fixed Price', 'Required for fixed-price contracts'),
            ]
            
            for req_clause, title, reason in required_clauses:
                if req_clause not in found_clauses:
                    missing.append({
                        'type': 'clause',
                        'reference': req_clause,
                        'requirement': title,
                        'reason': reason,
                        'severity': 'high',
                        'impact': 'Contract may lack proper payment and change order procedures'
                    })
        
        # Check for small business requirements
        if '52.219-8' in found_clauses or '52.219-9' in found_clauses:
            # Small business subcontracting plan is required
            if 'subcontracting plan' not in text_lower and 'subcontract plan' not in text_lower:
                missing.append({
                    'type': 'document',
                    'reference': 'Subcontracting Plan',
                    'requirement': 'Small Business Subcontracting Plan',
                    'reason': 'Required when FAR 52.219-8 or 52.219-9 is present',
                    'severity': 'high',
                    'impact': 'Non-compliance with small business subcontracting requirements'
                })
        
        # Track which clauses we've already checked to avoid duplicates
        checked_clauses = set()
        
        # Check for audit requirements
        if '52.215-14' in found_clauses and '52.215-2' not in found_clauses:
            # Audit clause present, check for record retention
            missing.append({
                'type': 'clause',
                'reference': '52.215-2',
                'requirement': 'Audit and Records - Negotiation',
                'reason': 'Should be present when other audit clauses (52.215-14) are included',
                'severity': 'medium',
                'impact': 'May lack comprehensive audit requirements'
            })
            checked_clauses.add('52.215-2')
        
        # Check for common required clauses that are often missing
        common_required = [
            ('52.203-3', 'Gratuities', 'Standard clause prohibiting gratuities', 'medium'),
            ('52.203-5', 'Covenant Against Contingent Fees', 'Standard clause prohibiting contingent fees', 'medium'),
        ]
        
        for clause_num, title, reason, severity in common_required:
            if clause_num not in found_clauses and clause_num not in checked_clauses:
                # Only flag if it's a cost-reimbursement or negotiated contract
                if 'cost' in contract_type.lower() or 'negotiated' in text_lower:
                    missing.append({
                        'type': 'clause',
                        'reference': clause_num,
                        'requirement': title,
                        'reason': reason,
                        'severity': severity,
                        'impact': f'May lack {title.lower()} requirements'
                    })
                    checked_clauses.add(clause_num)
        
        # Check for 52.215-2 separately if not already checked (for negotiated contracts)
        if '52.215-2' not in found_clauses and '52.215-2' not in checked_clauses:
            if 'cost' in contract_type.lower() or 'negotiated' in text_lower:
                missing.append({
                    'type': 'clause',
                    'reference': '52.215-2',
                    'requirement': 'Audit and Records - Negotiation',
                    'reason': 'Standard audit clause for negotiated/cost-reimbursement contracts',
                    'severity': 'medium',
                    'impact': 'May lack comprehensive audit requirements'
                })
                checked_clauses.add('52.215-2')
        
        # Check for Limitation of Cost clause for cost-reimbursement contracts
        if 'cost' in contract_type.lower() and '52.232-20' not in found_clauses:
            # Check if there's a mention of cost limitation without the clause
            if 'limitation of cost' in text_lower or 'cost limitation' in text_lower:
                missing.append({
                    'type': 'clause',
                    'reference': '52.232-20',
                    'requirement': 'Limitation of Cost',
                    'reason': 'Cost limitation mentioned but clause not explicitly included',
                    'severity': 'high',
                    'impact': 'Contract may not properly limit government liability for costs'
                })
        
        return missing



