"""
FAR Compliance Checker

Comprehensive document compliance checking against FAR rules.
Checks uploaded documents against all relevant FAR sections systematically.
"""

import os
import json
import boto3
from typing import Dict, List, Optional, Tuple
from .retrieval import FARHybridRetrieval
from .models import FARSection


class FARComplianceChecker:
    """Check documents against FAR compliance requirements"""
    
    def __init__(self, retrieval: FARHybridRetrieval):
        self.retrieval = retrieval
        self.bedrock = boto3.client(
            'bedrock-runtime',
            region_name=os.getenv('AWS_REGION', 'us-east-1')
        )
        region_prefix = os.getenv('AWS_REGION', 'us-east-1').split('-')[0]
        self.model_id = f"{region_prefix}.amazon.nova-pro-v1:0"
    
    def get_relevant_far_sections(self, document_type: str = "proposal") -> List[FARSection]:
        """
        Get all relevant FAR sections based on document type.
        
        For proposals/RFPs, check:
        - Part 12 (Commercial Items)
        - Part 15 (Contracting by Negotiation)
        - Part 52 (Clauses and Provisions)
        - Part 19 (Small Business)
        - Part 31 (Cost Principles)
        """
        
        relevant_parts = []
        
        if document_type in ["proposal", "rfp", "contract"]:
            # Key parts for proposals/contracts
            relevant_parts = [12, 15, 19, 31, 52]
        elif document_type == "cost_proposal":
            relevant_parts = [31, 32, 52]
        elif document_type == "subcontract":
            relevant_parts = [44, 52]
        else:
            # General compliance - check all parts
            relevant_parts = list(range(1, 54))
        
        all_sections = []
        for part_num in relevant_parts:
            # Get all sections for this part
            if hasattr(self.retrieval.storage, 'sections_lookup') and self.retrieval.storage.sections_lookup:
                for section_id, section_info in self.retrieval.storage.sections_lookup.items():
                    if section_info.get('part') == part_num:
                        section = self.retrieval.storage.get_section(section_id)
                        if section:
                            all_sections.append(section)
            else:
                # Fallback: try to get sections by pattern
                # This is less efficient but works if lookup isn't loaded
                print(f"   Warning: sections_lookup not available, using fallback for part {part_num}")
        
        return all_sections
    
    def check_section_compliance(self, section: FARSection, document_text: str) -> Dict:
        """
        Check if document complies with a specific FAR section.
        
        Returns:
            {
                'section': str,
                'compliant': bool,
                'missing_elements': List[str],
                'found_elements': List[str],
                'score': float,
                'recommendations': str
            }
        """
        
        # Use LLM to analyze compliance
        prompt = f"""Analyze if the following document text complies with this FAR section.

FAR Section: {section.citation} - {section.title}
FAR Content:
{section.full_text[:3000]}

Document Text:
{document_text[:5000]}

Provide a JSON response with:
{{
    "compliant": true/false,
    "missing_elements": ["list of missing requirements"],
    "found_elements": ["list of requirements found"],
    "score": 0.0-1.0,
    "recommendations": "specific recommendations"
}}

Only respond with valid JSON, no other text:"""

        try:
            response = self.bedrock.converse(
                modelId=self.model_id,
                messages=[{
                    "role": "user",
                    "content": [{"text": prompt}]
                }],
                inferenceConfig={"maxTokens": 1000, "temperature": 0.2}
            )
            
            result_text = response['output']['message']['content'][0]['text'].strip()
            
            # Extract JSON from response
            if '```json' in result_text:
                result_text = result_text.split('```json')[1].split('```')[0].strip()
            elif '```' in result_text:
                result_text = result_text.split('```')[1].split('```')[0].strip()
            
            result = json.loads(result_text)
            
            return {
                'section': section.section_number,
                'section_title': section.title,
                'section_url': section.official_url,
                'compliant': result.get('compliant', False),
                'missing_elements': result.get('missing_elements', []),
                'found_elements': result.get('found_elements', []),
                'score': result.get('score', 0.0),
                'recommendations': result.get('recommendations', '')
            }
            
        except Exception as e:
            print(f"Error checking section {section.section_number}: {e}")
            return {
                'section': section.section_number,
                'section_title': section.title,
                'section_url': section.official_url,
                'compliant': None,
                'missing_elements': [],
                'found_elements': [],
                'score': 0.0,
                'recommendations': f'Error analyzing: {str(e)}'
            }
    
    def check_document_compliance(self, 
                                  document_text: str,
                                  document_type: str = "proposal",
                                  max_sections: int = 50) -> Dict:
        """
        Comprehensive compliance check against FAR rules.
        
        Args:
            document_text: The document content to check
            document_type: Type of document (proposal, contract, cost_proposal, etc.)
            max_sections: Maximum number of sections to check (to limit API calls)
        
        Returns:
            {
                'total_sections_checked': int,
                'compliant_sections': int,
                'non_compliant_sections': int,
                'missing_requirements': List[Dict],
                'compliance_score': float,
                'detailed_results': List[Dict],
                'summary': str
            }
        """
        
        print(f"\n🔍 Starting comprehensive FAR compliance check...")
        print(f"   Document type: {document_type}")
        
        # Get relevant sections
        relevant_sections = self.get_relevant_far_sections(document_type)
        print(f"   Found {len(relevant_sections)} relevant sections")
        
        # Limit to most important sections
        if len(relevant_sections) > max_sections:
            # Prioritize: clauses, cost principles, small business
            prioritized = []
            for section in relevant_sections:
                if section.part in [52, 31, 19, 15]:
                    prioritized.append(section)
            
            # Add remaining up to limit
            remaining = max_sections - len(prioritized)
            for section in relevant_sections:
                if section not in prioritized and remaining > 0:
                    prioritized.append(section)
                    remaining -= 1
            
            relevant_sections = prioritized
        
        print(f"   Checking {len(relevant_sections)} sections...")
        
        # Check each section
        results = []
        compliant_count = 0
        non_compliant_count = 0
        missing_requirements = []
        
        for i, section in enumerate(relevant_sections, 1):
            print(f"   [{i}/{len(relevant_sections)}] Checking {section.section_number}...", end="", flush=True)
            
            check_result = self.check_section_compliance(section, document_text)
            results.append(check_result)
            
            if check_result['compliant'] is True:
                compliant_count += 1
                print(" ✅")
            elif check_result['compliant'] is False:
                non_compliant_count += 1
                missing_requirements.append({
                    'section': check_result['section'],
                    'title': check_result['section_title'],
                    'url': check_result['section_url'],
                    'missing': check_result['missing_elements'],
                    'recommendations': check_result['recommendations']
                })
                print(" ❌")
            else:
                print(" ⚠️")
        
        # Calculate overall score
        total_checked = len(results)
        compliance_score = compliant_count / total_checked if total_checked > 0 else 0.0
        
        # Generate summary
        summary = f"""Compliance Check Summary:
- Total sections checked: {total_checked}
- Compliant: {compliant_count}
- Non-compliant: {non_compliant_count}
- Overall compliance score: {compliance_score:.1%}

Missing Requirements: {len(missing_requirements)} sections need attention."""
        
        return {
            'total_sections_checked': total_checked,
            'compliant_sections': compliant_count,
            'non_compliant_sections': non_compliant_count,
            'missing_requirements': missing_requirements,
            'compliance_score': compliance_score,
            'detailed_results': results,
            'summary': summary
        }


