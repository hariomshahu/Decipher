#!/usr/bin/env python3
"""
MEL Agent API - Monitoring, Evaluation, and Learning Plan Generator

Generates comprehensive MEL plans using AI based on user input about their programs/projects.
Follows industry standards and best practices for MEL planning.
"""

import os
import json
import boto3
from flask import jsonify, request, Response, stream_with_context
from typing import Dict, List, Optional
from dotenv import load_dotenv
from datetime import datetime
from retrieval_system import RetrievalComparison
from filter_extractor import FilterExtractor
from mel_agent_improvements import (
    build_improved_search_queries,
    extract_data_from_sources,
    generate_mel_plan_multi_step,
    repair_json,
    fill_missing_sections,
    fill_missing_indicators,
    autofill_budget_total,
    fill_risk_mitigations,
    ensure_learning_studies,
    ensure_evaluation_timelines,
    populate_data_collection_timeline,
    populate_reflection_process,
    format_budget_percentages,
    rewrite_duplicate_indicators,
    fill_risk_details,
    fill_role_organizations
)

load_dotenv()

# Configuration
AWS_REGION = os.getenv('AWS_REGION', 'eu-north-1')
NOVA_PRO_MODEL = "us.amazon.nova-pro-v1:0"
S3_BUCKET = os.getenv('S3_BUCKET')
USE_MULTI_STEP_MEL = os.getenv('USE_MULTI_STEP_MEL', 'false').lower() == 'true'
NA_PLACEHOLDER_DEFAULT = "To be defined during program inception with implementing partners."
NA_PLACEHOLDERS_BY_FIELD = {
    'purpose': "Purpose will be refined with stakeholders during inception.",
    'methodology': "Detailed methodology will be co-created with the MEL team.",
    'timeline': "Timeline will be finalized once the implementation schedule is approved.",
    'responsible_party': "Responsible party will be assigned in coordination meetings.",
    'methodology_source': "Source will be cited once methodology is finalized.",
    'timeline_source': "Source will be cited once timeline is confirmed.",
    'impact': "Impact statement will be updated after baseline analysis.",
    'frequency': "Frequency to be set based on data collection capacity.",
    'process': "Process will be outlined during the first learning workshop.",
    'participants': "Participants will include program staff, stakeholders, and beneficiaries.",
    'budget_source': "Budget source to be confirmed with finance team."
}
NA_STRINGS = {'n/a', 'na', 'not available', 'tbd', 'tba', 'none'}

# Initialize AWS clients
bedrock_runtime = boto3.client('bedrock-runtime', region_name=AWS_REGION)
s3_client = boto3.client('s3', region_name=AWS_REGION)

# Initialize retrieval system for RAG
retrieval_system = RetrievalComparison()
filter_extractor = FilterExtractor()


def call_nova_pro(prompt, system_prompt=None, max_tokens=8192, temperature=0.7):
    """Call Amazon Nova Pro model"""
    messages = [{"role": "user", "content": [{"text": prompt}]}]

    request_body = {
        "messages": messages,
        "inferenceConfig": {
            "maxTokens": max_tokens,
            "temperature": temperature
        }
    }

    if system_prompt:
        request_body["system"] = [{"text": system_prompt}]

    try:
        response = bedrock_runtime.converse(
            modelId=NOVA_PRO_MODEL,
            **request_body
        )

        # Safely extract text from response
        try:
            return response['output']['message']['content'][0]['text']
        except (KeyError, IndexError, TypeError) as e:
            print(f"Error parsing Nova Pro response structure: {e}")
            raise Exception(f"Unexpected response structure from Nova Pro: {e}")

    except Exception as e:
        print(f"Error calling Nova Pro: {e}")
        raise


def replace_na_placeholders(value, field_name=None):
    """Replace generic N/A values with more helpful placeholders."""
    if value is None:
        return NA_PLACEHOLDERS_BY_FIELD.get(field_name, NA_PLACEHOLDER_DEFAULT)
    
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == "":
            return NA_PLACEHOLDERS_BY_FIELD.get(field_name, NA_PLACEHOLDER_DEFAULT)
        if stripped.lower() in NA_STRINGS:
            return NA_PLACEHOLDERS_BY_FIELD.get(field_name, NA_PLACEHOLDER_DEFAULT)
        return value
    
    if isinstance(value, list):
        return [replace_na_placeholders(item, field_name) for item in value]
    
    if isinstance(value, dict):
        return {k: replace_na_placeholders(v, k) for k, v in value.items()}
    
    return value


def combine_with_source(value, source):
    """Append source text if it's not already present in the value."""
    if value is None:
        value = 'N/A'
    value_str = str(value)
    
    if not source:
        return value_str
    
    source_str = str(source).strip()
    if not source_str or source_str.lower() == 'null':
        return value_str
    
    # If source is numeric and already referenced as [source], skip
    if source_str.isdigit() and f"[{source_str}]" in value_str:
        return value_str
    
    if source_str.lower() in value_str.lower():
        return value_str
    
    return f"{value_str} {source_str}"


def build_mel_generation_prompt(program_info: Dict, context: str = "", sources: List = None) -> str:
    """Build the prompt for MEL plan generation with context from RAG"""
    
    program_name = program_info.get('program_name', 'Program')
    program_description = program_info.get('description', '')
    objectives = program_info.get('objectives', [])
    duration = program_info.get('duration', '')
    location = program_info.get('location', '')
    target_beneficiaries = program_info.get('target_beneficiaries', '')
    budget = program_info.get('budget', '')
    sectors = program_info.get('sectors', [])
    organizations = program_info.get('organizations', [])
    
    source_references = ""
    if sources and len(sources) > 0:
        source_references = "\n\nRELEVANT SIMILAR PROGRAM DOCUMENTS AND MEL PLAN EXAMPLES FROM KNOWLEDGE BASE:\n"
        # Use display_id if available, otherwise use index+1
        for s in sources[:10]:
            source_num = s.get('display_id', sources.index(s) + 1)
            source_references += f"[{source_num}] {s['title']}\n"
        source_references += "\n\nCRITICAL CITATION REQUIREMENT:\n"
        source_references += "When using ANY data, numbers, baselines, targets, indicators, methods, or approaches from the above sources in your MEL plan, you MUST cite the source using [X] format where X is the source number.\n\n"
        source_references += "Examples of required citations:\n"
        source_references += "- Baselines: 'Baseline: 30% [1]' (if from Source 1)\n"
        source_references += "- Targets: 'Target Year 1: 28% [{2}]' (if from Source 2)\n"
        source_references += "- Indicators: 'Stunting prevalence [1, 3]' (if from Sources 1 and 3)\n"
        source_references += "- Budget amounts: 'Budget: $500,000 [4]' (if from Source 4)\n"
        source_references += "- Methods: 'Household surveys [1, 2]' (if from Sources 1 and 2)\n"
        source_references += "- Evaluation approaches: 'Midterm evaluation at Year 3 [5]' (if from Source 5)\n\n"
        source_references += "IMPORTANT: Cite sources whenever you:\n"
        source_references += "1. Use specific numbers (baselines, targets, percentages, amounts)\n"
        source_references += "2. Adapt indicators from similar programs\n"
        source_references += "3. Use data collection methods from similar contexts\n"
        source_references += "4. Reference evaluation timelines or approaches\n"
        source_references += "5. Include budget figures or breakdowns\n\n"
        source_references += "This ensures transparency and shows where the MEL plan data comes from."
    
    prompt = f"""You are an expert MEL (Monitoring, Evaluation, and Learning) consultant. Generate a comprehensive, professional MEL plan following industry best practices (USAID, UN, World Bank standards).

Program Information:
- Program Name: {program_name}
- Description: {program_description}
- Objectives: {', '.join(objectives) if objectives else 'Not specified'}
- Duration: {duration if duration else 'Not specified'}
- Location: {location if location else 'Not specified'}
- Target Beneficiaries: {target_beneficiaries if target_beneficiaries else 'Not specified'}
- Budget: {budget if budget else 'Not specified'}
- Sectors: {', '.join(sectors) if sectors else 'Not specified'}
- Implementing Organizations: {', '.join(organizations) if organizations else 'Not specified'}

{source_references}

{context if context else ''}

Generate a comprehensive MEL plan in JSON format with the following structure:

{{
    "executive_summary": "Brief overview of the MEL plan (2-3 paragraphs)",
    "program_overview": {{
        "program_name": "...",
        "description": "...",
        "objectives": [...],
        "duration": "...",
        "location": "...",
        "target_beneficiaries": "...",
        "key_stakeholders": [...]
    }},
    "theory_of_change": {{
        "description": "Detailed explanation of how program activities lead to outcomes",
        "inputs": [...],
        "activities": [...],
        "outputs": [...],
        "outcomes": {{
            "short_term": [...],
            "medium_term": [...],
            "long_term": [...]
        }},
        "impact": [...]
    }},
    "logical_framework": {{
        "goal": "...",
        "outcomes": [
            {{
                "outcome": "...",
                "indicators": [
                    {{
                        "name": "...",
                        "description": "...",
                        "baseline": "... [X] or baseline with inline citation like '30% [1]'",
                        "target": "... [X] or target with inline citation like '25% [{2}]'",
                        "data_source": "...",
                        "collection_method": "... [X] if method came from source",
                        "frequency": "...",
                        "responsibility": "..."
                    }}
                ],
                "assumptions": [...]
            }}
        ]
    }},
    "indicators": [
        {{
            "indicator_id": "...",
            "name": "...",
            "description": "...",
            "type": "output/outcome/impact",
            "unit": "...",
            "baseline": "... [X] or '30% [1]' if from source (include citation inline)",
            "baseline_source": "[X] or null - cite source number(s) if baseline came from similar programs",
            "targets": [
                {{
                    "period": "...",
                    "target_value": "... [X] or '500 sessions [{2}]' if from source (include citation inline)",
                    "target_source": "[X] or null - cite source number(s) if target came from similar programs"
                }}
            ],
            "data_source": "...",
            "collection_method": "... [X] if method came from source",
            "method_source": "[X] or null - cite source number(s) if collection method came from similar programs",
            "frequency": "...",
            "responsible_party": "...",
            "disaggregation": [...],
            "indicator_source": "[X] or null - cite source number(s) if indicator was adapted from similar programs"
        }}
    ],
    "data_collection": {{
        "methods": [
            {{
                "method": "...",
                "description": "...",
                "indicators_measured": [...],
                "frequency": "...",
                "tools": [...],
                "responsibility": "..."
            }}
        ],
        "data_quality_assurance": {{
            "checks": [...],
            "validation_process": "...",
            "storage": "..."
        }},
        "timeline": [
            {{
                "activity": "...",
                "month": "...",
                "responsibility": "..."
            }}
        ]
    }},
    "evaluation_plan": {{
        "baseline_study": {{
            "purpose": "...",
            "methodology": "... [X] if method came from source",
            "methodology_source": "[X] or null - cite source number(s) if methodology came from similar programs",
            "timeline": "... [X] if timeline was informed by source",
            "timeline_source": "[X] or null - cite source number(s) if timeline was informed by similar programs",
            "responsible_party": "..."
        }},
        "midterm_evaluation": {{
            "purpose": "...",
            "methodology": "... [X] if method came from source",
            "methodology_source": "[X] or null - cite source number(s) if methodology came from similar programs",
            "timeline": "... [X] if timeline was informed by source",
            "timeline_source": "[X] or null - cite source number(s) if timeline was informed by similar programs",
            "responsible_party": "..."
        }},
        "final_evaluation": {{
            "purpose": "...",
            "methodology": "... [X] if method came from source",
            "methodology_source": "[X] or null - cite source number(s) if methodology came from similar programs",
            "timeline": "... [X] if timeline was informed by source",
            "timeline_source": "[X] or null - cite source number(s) if timeline was informed by similar programs",
            "responsible_party": "..."
        }},
        "learning_studies": [
            {{
                "topic": "...",
                "purpose": "...",
                "methodology": "...",
                "timeline": "..."
            }}
        ]
    }},
    "data_management": {{
        "system": "...",
        "storage": "...",
        "security": "...",
        "access_control": "...",
        "backup": "...",
        "data_retention": "..."
    }},
    "analysis_and_reporting": {{
        "analysis_frequency": "...",
        "reporting_schedule": [
            {{
                "report_type": "...",
                "frequency": "...",
                "audience": "...",
                "format": "...",
                "responsibility": "..."
            }}
        ],
        "dashboard_indicators": [...]
    }},
    "learning_and_adaptation": {{
        "learning_questions": [...],
        "adaptation_mechanisms": [...],
        "reflection_sessions": {{
            "frequency": "...",
            "participants": [...],
            "process": "..."
        }},
        "feedback_loops": [...]
    }},
    "roles_and_responsibilities": [
        {{
            "role": "...",
            "organization": "...",
            "responsibilities": [...]
        }}
    ],
    "budget": {{
        "total_mel_budget": "... [X] or '$500,000 [4]' if from source (include citation inline)",
        "budget_source": "[X] or null - cite source number(s) if budget was informed by similar programs",
        "breakdown": [
            {{
                "activity": "...",
                "amount": "... [X] or '$50,000 [1]' if from source (include citation inline)",
                "amount_source": "[X] or null - cite source number(s) if amount was informed by similar programs",
                "percentage": "..."
            }}
        ]
    }},
    "risks_and_mitigation": [
        {{
            "risk": "...",
            "impact": "...",
            "probability": "...",
            "mitigation_strategy": "..."
        }}
    ],
    "annex": {{
        "indicator_tracking_table": "...",
        "data_collection_tools": [...],
        "reporting_templates": [...]
    }}
}}

CRITICAL INSTRUCTIONS:
The MEL plan you generate MUST be informed by the similar program documents provided above. This is essential because:
1. Similar programs in similar contexts provide real-world examples of what works
2. The knowledge base contains actual MEL plans and program documents from similar projects
3. Using insights from similar programs ensures your MEL plan is practical and contextually appropriate

MANDATORY SOURCE CITATION:
When you use ANY data from the similar program documents, you MUST cite the source in the format [X] where X is the source number:
- Include citations directly in the baseline, target, and description fields
- For example: "Baseline: 30% [1]" or "Target Year 1: 500 sessions [{2}]" or "Stunting prevalence indicator adapted from similar programs [1, 3]"
- If a number comes from multiple sources, cite all: [1, 2, 3]
- If a number is estimated/generated without direct source data, use "estimated" or leave citation empty
- Citations should appear inline with the numbers/indicators they reference

Ensure the MEL plan is:
1. INFORMED BY SIMILAR PROGRAMS: Use indicators, methods, baselines, targets, and approaches from the similar program documents provided
2. PROPERLY CITED: Every baseline, target, indicator, method, or budget figure from similar programs must cite the source [X]
3. Comprehensive and aligned with industry standards (USAID, UN, World Bank)
4. Specific to the program context provided above
5. Actionable with clear responsibilities and timelines
6. Includes both quantitative and qualitative indicators (learn from similar programs and cite sources)
7. Emphasizes learning and adaptation
8. Includes realistic targets and baselines with source citations showing where they came from
9. Addresses data quality and management
10. Includes evaluation and learning components with methodology sources cited
11. ADAPTS BEST PRACTICES from the similar program examples with proper citations
12. Reflects lessons learned from similar contexts with source references

Return ONLY valid JSON, no additional text or markdown formatting."""
    
    return prompt


def generate_mel_plan_template(program_info: Dict) -> Dict:
    """
    Generate a comprehensive MEL plan based on program information
    
    Args:
        program_info: Dictionary containing program details
        
    Returns:
        Dictionary with complete MEL plan structure
    """
    
    program_name = program_info.get('program_name', 'Program')
    program_description = program_info.get('description', '')
    objectives = program_info.get('objectives', [])
    duration = program_info.get('duration', '')
    location = program_info.get('location', '')
    target_beneficiaries = program_info.get('target_beneficiaries', '')
    budget = program_info.get('budget', '')
    sectors = program_info.get('sectors', [])
    organizations = program_info.get('organizations', [])
    
    # Build comprehensive prompt for MEL plan generation
    prompt = f"""You are an expert MEL (Monitoring, Evaluation, and Learning) consultant. Generate a comprehensive, professional MEL plan following industry best practices (USAID, UN, World Bank standards).

Program Information:
- Program Name: {program_name}
- Description: {program_description}
- Objectives: {', '.join(objectives) if objectives else 'Not specified'}
- Duration: {duration if duration else 'Not specified'}
- Location: {location if location else 'Not specified'}
- Target Beneficiaries: {target_beneficiaries if target_beneficiaries else 'Not specified'}
- Budget: {budget if budget else 'Not specified'}
- Sectors: {', '.join(sectors) if sectors else 'Not specified'}
- Implementing Organizations: {', '.join(organizations) if organizations else 'Not specified'}

Generate a comprehensive MEL plan in JSON format with the following structure:

{{
    "executive_summary": "Brief overview of the MEL plan (2-3 paragraphs)",
    "program_overview": {{
        "program_name": "...",
        "description": "...",
        "objectives": [...],
        "duration": "...",
        "location": "...",
        "target_beneficiaries": "...",
        "key_stakeholders": [...]
    }},
    "theory_of_change": {{
        "description": "Detailed explanation of how program activities lead to outcomes",
        "inputs": [...],
        "activities": [...],
        "outputs": [...],
        "outcomes": {{
            "short_term": [...],
            "medium_term": [...],
            "long_term": [...]
        }},
        "impact": [...]
    }},
    "logical_framework": {{
        "goal": "...",
        "outcomes": [
            {{
                "outcome": "...",
                "indicators": [
                    {{
                        "name": "...",
                        "description": "...",
                        "baseline": "... [X] or baseline with inline citation like '30% [1]'",
                        "target": "... [X] or target with inline citation like '25% [{2}]'",
                        "data_source": "...",
                        "collection_method": "... [X] if method came from source",
                        "frequency": "...",
                        "responsibility": "..."
                    }}
                ],
                "assumptions": [...]
            }}
        ]
    }},
    "indicators": [
        {{
            "indicator_id": "...",
            "name": "...",
            "description": "...",
            "type": "output/outcome/impact",
            "unit": "...",
            "baseline": "... [X] or '30% [1]' if from source (include citation inline)",
            "baseline_source": "[X] or null - cite source number(s) if baseline came from similar programs",
            "targets": [
                {{
                    "period": "...",
                    "target_value": "... [X] or '500 sessions [{2}]' if from source (include citation inline)",
                    "target_source": "[X] or null - cite source number(s) if target came from similar programs"
                }}
            ],
            "data_source": "...",
            "collection_method": "... [X] if method came from source",
            "method_source": "[X] or null - cite source number(s) if collection method came from similar programs",
            "frequency": "...",
            "responsible_party": "...",
            "disaggregation": [...],
            "indicator_source": "[X] or null - cite source number(s) if indicator was adapted from similar programs"
        }}
    ],
    "data_collection": {{
        "methods": [
            {{
                "method": "...",
                "description": "...",
                "indicators_measured": [...],
                "frequency": "...",
                "tools": [...],
                "responsibility": "..."
            }}
        ],
        "data_quality_assurance": {{
            "checks": [...],
            "validation_process": "...",
            "storage": "..."
        }},
        "timeline": [
            {{
                "activity": "...",
                "month": "...",
                "responsibility": "..."
            }}
        ]
    }},
    "evaluation_plan": {{
        "baseline_study": {{
            "purpose": "...",
            "methodology": "... [X] if method came from source",
            "methodology_source": "[X] or null - cite source number(s) if methodology came from similar programs",
            "timeline": "... [X] if timeline was informed by source",
            "timeline_source": "[X] or null - cite source number(s) if timeline was informed by similar programs",
            "responsible_party": "..."
        }},
        "midterm_evaluation": {{
            "purpose": "...",
            "methodology": "... [X] if method came from source",
            "methodology_source": "[X] or null - cite source number(s) if methodology came from similar programs",
            "timeline": "... [X] if timeline was informed by source",
            "timeline_source": "[X] or null - cite source number(s) if timeline was informed by similar programs",
            "responsible_party": "..."
        }},
        "final_evaluation": {{
            "purpose": "...",
            "methodology": "... [X] if method came from source",
            "methodology_source": "[X] or null - cite source number(s) if methodology came from similar programs",
            "timeline": "... [X] if timeline was informed by source",
            "timeline_source": "[X] or null - cite source number(s) if timeline was informed by similar programs",
            "responsible_party": "..."
        }},
        "learning_studies": [
            {{
                "topic": "...",
                "purpose": "...",
                "methodology": "...",
                "timeline": "..."
            }}
        ]
    }},
    "data_management": {{
        "system": "...",
        "storage": "...",
        "security": "...",
        "access_control": "...",
        "backup": "...",
        "data_retention": "..."
    }},
    "analysis_and_reporting": {{
        "analysis_frequency": "...",
        "reporting_schedule": [
            {{
                "report_type": "...",
                "frequency": "...",
                "audience": "...",
                "format": "...",
                "responsibility": "..."
            }}
        ],
        "dashboard_indicators": [...]
    }},
    "learning_and_adaptation": {{
        "learning_questions": [...],
        "adaptation_mechanisms": [...],
        "reflection_sessions": {{
            "frequency": "...",
            "participants": [...],
            "process": "..."
        }},
        "feedback_loops": [...]
    }},
    "roles_and_responsibilities": [
        {{
            "role": "...",
            "organization": "...",
            "responsibilities": [...]
        }}
    ],
    "budget": {{
        "total_mel_budget": "... [X] or '$500,000 [4]' if from source (include citation inline)",
        "budget_source": "[X] or null - cite source number(s) if budget was informed by similar programs",
        "breakdown": [
            {{
                "activity": "...",
                "amount": "... [X] or '$50,000 [1]' if from source (include citation inline)",
                "amount_source": "[X] or null - cite source number(s) if amount was informed by similar programs",
                "percentage": "..."
            }}
        ]
    }},
    "risks_and_mitigation": [
        {{
            "risk": "...",
            "impact": "...",
            "probability": "...",
            "mitigation_strategy": "..."
        }}
    ],
    "annex": {{
        "indicator_tracking_table": "...",
        "data_collection_tools": [...],
        "reporting_templates": [...]
    }}
}}

Ensure the MEL plan is:
1. Comprehensive and aligned with industry standards
2. Specific to the program context provided
3. Actionable with clear responsibilities and timelines
4. Includes both quantitative and qualitative indicators
5. Emphasizes learning and adaptation
6. Includes realistic targets and baselines
7. Addresses data quality and management
8. Includes evaluation and learning components

Return ONLY valid JSON, no additional text or markdown formatting."""

    system_prompt = """You are an expert MEL consultant with extensive experience in creating Monitoring, Evaluation, and Learning plans for international development programs. You follow USAID, UN, and World Bank standards. You create practical, comprehensive, and actionable MEL plans."""

    try:
        response = call_nova_pro(
            prompt,
            system_prompt=system_prompt,
            max_tokens=8192,
            temperature=0.7
        )
        
        # Try to extract JSON from response (handle cases where AI adds markdown or extra text)
        response_clean = response.strip()
        
        # Remove markdown code blocks if present
        if response_clean.startswith("```json"):
            response_clean = response_clean[7:]
        elif response_clean.startswith("```"):
            response_clean = response_clean[3:]
        if response_clean.endswith("```"):
            response_clean = response_clean[:-3]
        response_clean = response_clean.strip()
        
        # Parse JSON
        try:
            mel_plan = json.loads(response_clean)
        except json.JSONDecodeError as e:
            # If JSON parsing fails, try to extract JSON object from text
            import re
            json_match = re.search(r'\{.*\}', response_clean, re.DOTALL)
            if json_match:
                mel_plan = json.loads(json_match.group())
            else:
                raise Exception(f"Could not parse JSON from response: {e}")
        
        # Add metadata
        mel_plan['metadata'] = {
            'generated_date': datetime.now().isoformat(),
            'program_name': program_name,
            'version': '1.0'
        }
        
        return mel_plan
        
    except Exception as e:
        print(f"Error generating MEL plan: {e}")
        raise


def generate_mel_plan_pdf(mel_plan: Dict) -> str:
    """
    Generate a formatted PDF/text version of the MEL plan for download
    
    Args:
        mel_plan: Dictionary containing MEL plan
        
    Returns:
        Formatted text representation of MEL plan
    """
    
    lines = []
    lines.append("=" * 80)
    lines.append("MONITORING, EVALUATION, AND LEARNING (MEL) PLAN")
    lines.append("=" * 80)
    lines.append("")
    
    # Executive Summary
    if 'executive_summary' in mel_plan:
        lines.append("EXECUTIVE SUMMARY")
        lines.append("-" * 80)
        lines.append(mel_plan['executive_summary'])
        lines.append("")
    
    # Program Overview
    if 'program_overview' in mel_plan:
        po = mel_plan['program_overview']
        lines.append("1. PROGRAM OVERVIEW")
        lines.append("-" * 80)
        lines.append(f"Program Name: {po.get('program_name', 'N/A')}")
        lines.append(f"Description: {po.get('description', 'N/A')}")
        lines.append(f"Duration: {po.get('duration', 'N/A')}")
        lines.append(f"Location: {po.get('location', 'N/A')}")
        lines.append(f"Target Beneficiaries: {po.get('target_beneficiaries', 'N/A')}")
        if po.get('objectives'):
            lines.append("Objectives:")
            for obj in po['objectives']:
                lines.append(f"  - {obj}")
        if po.get('key_stakeholders'):
            lines.append("Key Stakeholders:")
            for sh in po['key_stakeholders']:
                lines.append(f"  - {sh}")
        lines.append("")
    
    # Theory of Change
    if 'theory_of_change' in mel_plan:
        toc = mel_plan['theory_of_change']
        lines.append("2. THEORY OF CHANGE")
        lines.append("-" * 80)
        lines.append(toc.get('description', 'N/A'))
        lines.append("")
        
        if toc.get('inputs'):
            lines.append("Inputs:")
            for inp in toc['inputs']:
                lines.append(f"  - {inp}")
        if toc.get('activities'):
            lines.append("Activities:")
            for act in toc['activities']:
                lines.append(f"  - {act}")
        if toc.get('outputs'):
            lines.append("Outputs:")
            for out in toc['outputs']:
                lines.append(f"  - {out}")
        
        if 'outcomes' in toc:
            outcomes = toc['outcomes']
            if outcomes.get('short_term'):
                lines.append("Short-term Outcomes:")
                for out in outcomes['short_term']:
                    lines.append(f"  - {out}")
            if outcomes.get('medium_term'):
                lines.append("Medium-term Outcomes:")
                for out in outcomes['medium_term']:
                    lines.append(f"  - {out}")
            if outcomes.get('long_term'):
                lines.append("Long-term Outcomes:")
                for out in outcomes['long_term']:
                    lines.append(f"  - {out}")
        
        if toc.get('impact'):
            lines.append("Impact:")
            for imp in toc['impact']:
                lines.append(f"  - {imp}")
        lines.append("")
    
    # Logical Framework
    if 'logical_framework' in mel_plan:
        logframe = mel_plan['logical_framework']
        lines.append("3. LOGICAL FRAMEWORK")
        lines.append("-" * 80)
        lines.append(f"Goal: {logframe.get('goal', 'N/A')}")
        lines.append("")
        
        if logframe.get('outcomes'):
            lines.append("Outcomes and Indicators:")
            for i, outcome in enumerate(logframe['outcomes'], 1):
                lines.append(f"\n3.{i} Outcome: {outcome.get('outcome', 'N/A')}")
                if outcome.get('indicators'):
                    for j, ind in enumerate(outcome['indicators'], 1):
                        lines.append(f"  Indicator {j}: {ind.get('name', 'N/A')}")
                        lines.append(f"    Description: {ind.get('description', 'N/A')}")
                        baseline = combine_with_source(ind.get('baseline', 'N/A'), ind.get('baseline_source', ''))
                        lines.append(f"    Baseline: {baseline}")
                        
                        target = combine_with_source(ind.get('target', 'N/A'), ind.get('target_source', ''))
                        lines.append(f"    Target: {target}")
                        
                        lines.append(f"    Data Source: {ind.get('data_source', 'N/A')}")
                        
                        method = combine_with_source(ind.get('collection_method', 'N/A'), ind.get('method_source', ''))
                        lines.append(f"    Collection Method: {method}")
                        lines.append(f"    Frequency: {ind.get('frequency', 'N/A')}")
                        lines.append(f"    Responsibility: {ind.get('responsibility', 'N/A')}")
                if outcome.get('assumptions'):
                    lines.append(f"  Assumptions:")
                    for ass in outcome['assumptions']:
                        lines.append(f"    - {ass}")
        lines.append("")
    
    # Indicators
    if 'indicators' in mel_plan:
        lines.append("4. INDICATORS MATRIX")
        lines.append("-" * 80)
        for i, ind in enumerate(mel_plan['indicators'], 1):
            lines.append(f"\nIndicator {i}: {ind.get('name', 'N/A')}")
            lines.append(f"  ID: {ind.get('indicator_id', 'N/A')}")
            lines.append(f"  Description: {ind.get('description', 'N/A')}")
            lines.append(f"  Type: {ind.get('type', 'N/A')}")
            lines.append(f"  Unit: {ind.get('unit', 'N/A')}")
            baseline = combine_with_source(ind.get('baseline', 'N/A'), ind.get('baseline_source', ''))
            lines.append(f"  Baseline: {baseline}")
            
            if ind.get('targets'):
                lines.append(f"  Targets:")
                for target in ind['targets']:
                    target_value = combine_with_source(target.get('target_value', 'N/A'), target.get('target_source', ''))
                    lines.append(f"    {target.get('period', 'N/A')}: {target_value}")
            
            # Add indicator source if available
            indicator_source = ind.get('indicator_source', '')
            if indicator_source and indicator_source != 'null' and indicator_source.strip():
                lines.append(f"  Source: Indicator adapted from similar programs {indicator_source}")
            
            lines.append(f"  Data Source: {ind.get('data_source', 'N/A')}")
            
            method = combine_with_source(ind.get('collection_method', 'N/A'), ind.get('method_source', ''))
            lines.append(f"  Collection Method: {method}")
            lines.append(f"  Frequency: {ind.get('frequency', 'N/A')}")
            lines.append(f"  Responsible Party: {ind.get('responsible_party', 'N/A')}")
            if ind.get('disaggregation'):
                lines.append(f"  Disaggregation: {', '.join(ind['disaggregation'])}")
        lines.append("")
    
    # Data Collection
    if 'data_collection' in mel_plan:
        dc = mel_plan['data_collection']
        lines.append("5. DATA COLLECTION PLAN")
        lines.append("-" * 80)
        if dc.get('methods'):
            lines.append("Collection Methods:")
            for i, method in enumerate(dc['methods'], 1):
                lines.append(f"\n  5.{i} {method.get('method', 'N/A')}")
                lines.append(f"    Description: {method.get('description', 'N/A')}")
                if method.get('indicators_measured'):
                    lines.append(f"    Indicators Measured: {', '.join(method['indicators_measured'])}")
                lines.append(f"    Frequency: {method.get('frequency', 'N/A')}")
                if method.get('tools'):
                    lines.append(f"    Tools: {', '.join(method['tools'])}")
                lines.append(f"    Responsibility: {method.get('responsibility', 'N/A')}")
        
        if 'data_quality_assurance' in dc:
            dqa = dc['data_quality_assurance']
            lines.append("\nData Quality Assurance:")
            if dqa.get('checks'):
                lines.append("  Quality Checks:")
                for check in dqa['checks']:
                    lines.append(f"    - {check}")
            lines.append(f"  Validation Process: {dqa.get('validation_process', 'N/A')}")
            lines.append(f"  Storage: {dqa.get('storage', 'N/A')}")
        
        if dc.get('timeline'):
            lines.append("\nData Collection Timeline:")
            for item in dc['timeline']:
                if isinstance(item, dict):
                    lines.append(f"  {item.get('month', 'N/A')}: {item.get('activity', 'N/A')} (Responsible: {item.get('responsibility', 'N/A')})")
                else:
                    lines.append(f"  {item}")
        lines.append("")
    
    # Evaluation Plan
    if 'evaluation_plan' in mel_plan:
        ep = mel_plan['evaluation_plan']
        lines.append("6. EVALUATION PLAN")
        lines.append("-" * 80)
        
        if 'baseline_study' in ep:
            bs = ep['baseline_study']
            lines.append("\n6.1 Baseline Study")
            lines.append(f"  Purpose: {bs.get('purpose', 'N/A')}")
            methodology = bs.get('methodology', 'N/A')
            methodology_source = bs.get('methodology_source', '')
            if methodology_source and methodology_source != 'null' and methodology_source.strip():
                methodology = f"{methodology} {methodology_source}"
            lines.append(f"  Methodology: {methodology}")
            timeline = bs.get('timeline', 'N/A')
            timeline_source = bs.get('timeline_source', '')
            if timeline_source and timeline_source != 'null' and timeline_source.strip():
                timeline = f"{timeline} {timeline_source}"
            lines.append(f"  Timeline: {timeline}")
            lines.append(f"  Responsible Party: {bs.get('responsible_party', 'N/A')}")
        
        if 'midterm_evaluation' in ep:
            me = ep['midterm_evaluation']
            lines.append("\n6.2 Midterm Evaluation")
            lines.append(f"  Purpose: {me.get('purpose', 'N/A')}")
            methodology = me.get('methodology', 'N/A')
            methodology_source = me.get('methodology_source', '')
            if methodology_source and methodology_source != 'null' and methodology_source.strip():
                methodology = f"{methodology} {methodology_source}"
            lines.append(f"  Methodology: {methodology}")
            timeline = me.get('timeline', 'N/A')
            timeline_source = me.get('timeline_source', '')
            if timeline_source and timeline_source != 'null' and timeline_source.strip():
                timeline = f"{timeline} {timeline_source}"
            lines.append(f"  Timeline: {timeline}")
            lines.append(f"  Responsible Party: {me.get('responsible_party', 'N/A')}")
        
        if 'final_evaluation' in ep:
            fe = ep['final_evaluation']
            lines.append("\n6.3 Final Evaluation")
            lines.append(f"  Purpose: {fe.get('purpose', 'N/A')}")
            methodology = fe.get('methodology', 'N/A')
            methodology_source = fe.get('methodology_source', '')
            if methodology_source and methodology_source != 'null' and methodology_source.strip():
                methodology = f"{methodology} {methodology_source}"
            lines.append(f"  Methodology: {methodology}")
            timeline = fe.get('timeline', 'N/A')
            timeline_source = fe.get('timeline_source', '')
            if timeline_source and timeline_source != 'null' and timeline_source.strip():
                timeline = f"{timeline} {timeline_source}"
            lines.append(f"  Timeline: {timeline}")
            lines.append(f"  Responsible Party: {fe.get('responsible_party', 'N/A')}")
        
        if ep.get('learning_studies'):
            lines.append("\n6.4 Learning Studies")
            for i, study in enumerate(ep['learning_studies'], 1):
                lines.append(f"\n  Study {i}: {study.get('topic', 'N/A')}")
                lines.append(f"    Purpose: {study.get('purpose', 'N/A')}")
                lines.append(f"    Methodology: {study.get('methodology', 'N/A')}")
                lines.append(f"    Timeline: {study.get('timeline', 'N/A')}")
        lines.append("")
    
    # Data Management
    if 'data_management' in mel_plan:
        dm = mel_plan['data_management']
        lines.append("7. DATA MANAGEMENT")
        lines.append("-" * 80)
        lines.append(f"System: {dm.get('system', 'N/A')}")
        lines.append(f"Storage: {dm.get('storage', 'N/A')}")
        lines.append(f"Security: {dm.get('security', 'N/A')}")
        lines.append(f"Access Control: {dm.get('access_control', 'N/A')}")
        lines.append(f"Backup: {dm.get('backup', 'N/A')}")
        lines.append(f"Data Retention: {dm.get('data_retention', 'N/A')}")
        lines.append("")
    
    # Analysis and Reporting
    if 'analysis_and_reporting' in mel_plan:
        ar = mel_plan['analysis_and_reporting']
        lines.append("8. ANALYSIS AND REPORTING")
        lines.append("-" * 80)
        lines.append(f"Analysis Frequency: {ar.get('analysis_frequency', 'N/A')}")
        if ar.get('reporting_schedule'):
            lines.append("\nReporting Schedule:")
            for i, report in enumerate(ar['reporting_schedule'], 1):
                if isinstance(report, dict):
                    lines.append(f"\n  Report {i}: {report.get('report_type', 'N/A')}")
                    lines.append(f"    Frequency: {report.get('frequency', 'N/A')}")
                    lines.append(f"    Audience: {report.get('audience', 'N/A')}")
                    lines.append(f"    Format: {report.get('format', 'N/A')}")
                    lines.append(f"    Responsibility: {report.get('responsibility', 'N/A')}")
                else:
                    lines.append(f"\n  Report {i}: {report}")
        if ar.get('dashboard_indicators'):
            lines.append(f"\nDashboard Indicators: {', '.join(ar['dashboard_indicators'])}")
        lines.append("")
    
    # Learning and Adaptation
    if 'learning_and_adaptation' in mel_plan:
        la = mel_plan['learning_and_adaptation']
        lines.append("9. LEARNING AND ADAPTATION")
        lines.append("-" * 80)
        if la.get('learning_questions'):
            lines.append("Learning Questions:")
            for q in la['learning_questions']:
                lines.append(f"  - {q}")
        if la.get('adaptation_mechanisms'):
            lines.append("\nAdaptation Mechanisms:")
            for mech in la['adaptation_mechanisms']:
                lines.append(f"  - {mech}")
        if 'reflection_sessions' in la:
            rs = la['reflection_sessions']
            lines.append(f"\nReflection Sessions:")
            lines.append(f"  Frequency: {rs.get('frequency', 'N/A')}")
            participants = rs.get('participants')
            if isinstance(participants, list):
                lines.append(f"  Participants: {', '.join(participants)}")
            elif isinstance(participants, str) and participants.strip():
                lines.append(f"  Participants: {participants}")
            lines.append(f"  Process: {rs.get('process', 'N/A')}")
        if la.get('feedback_loops'):
            lines.append("\nFeedback Loops:")
            for loop in la['feedback_loops']:
                lines.append(f"  - {loop}")
        lines.append("")
    
    # Roles and Responsibilities
    if 'roles_and_responsibilities' in mel_plan:
        lines.append("10. ROLES AND RESPONSIBILITIES")
        lines.append("-" * 80)
        for i, role in enumerate(mel_plan['roles_and_responsibilities'], 1):
            lines.append(f"\n{role.get('role', 'N/A')} ({role.get('organization', 'N/A')})")
            responsibilities = role.get('responsibilities')
            if isinstance(responsibilities, list):
                for resp in responsibilities:
                    lines.append(f"  - {resp}")
            elif isinstance(responsibilities, str) and responsibilities.strip():
                lines.append(f"  - {responsibilities}")
        lines.append("")
    
    # Budget
    if 'budget' in mel_plan:
        budget = mel_plan['budget']
        lines.append("11. MEL BUDGET")
        lines.append("-" * 80)
        total_budget = budget.get('total_mel_budget', 'N/A')
        budget_source = budget.get('budget_source', '')
        if budget_source and budget_source != 'null' and budget_source.strip():
            total_budget = f"{total_budget} {budget_source}"
        lines.append(f"Total MEL Budget: {total_budget}")
        if budget.get('breakdown'):
            lines.append("\nBudget Breakdown:")
            for item in budget['breakdown']:
                amount = item.get('amount', 'N/A')
                amount_source = item.get('amount_source', '')
                if amount_source and amount_source != 'null' and amount_source.strip():
                    amount = f"{amount} {amount_source}"
                lines.append(f"  {item.get('activity', 'N/A')}: {amount} ({item.get('percentage', 'N/A')})")
        lines.append("")
    
    # Risks and Mitigation
    if 'risks_and_mitigation' in mel_plan:
        lines.append("12. RISKS AND MITIGATION")
        lines.append("-" * 80)
        for i, risk in enumerate(mel_plan['risks_and_mitigation'], 1):
            lines.append(f"\nRisk {i}: {risk.get('risk', 'N/A')}")
            lines.append(f"  Impact: {risk.get('impact', 'N/A')}")
            lines.append(f"  Probability: {risk.get('probability', 'N/A')}")
            lines.append(f"  Mitigation Strategy: {risk.get('mitigation_strategy', 'N/A')}")
        lines.append("")
    
    # Metadata
    if 'metadata' in mel_plan:
        meta = mel_plan['metadata']
        lines.append("=" * 80)
        lines.append("DOCUMENT METADATA")
        lines.append("=" * 80)
        lines.append(f"Generated Date: {meta.get('generated_date', 'N/A')}")
        lines.append(f"Program Name: {meta.get('program_name', 'N/A')}")
        lines.append(f"Version: {meta.get('version', 'N/A')}")
        lines.append("")
    
    return "\n".join(lines)


def generate_presigned_url(s3_key, expiration=3600):
    """Generate presigned URL for S3 object"""
    try:
        url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': S3_BUCKET, 'Key': s3_key},
            ExpiresIn=expiration
        )
        return url
    except Exception as e:
        print(f"Error generating presigned URL: {e}")
        return None


def register_mel_agent_routes(app):
    """Register MEL Agent API routes"""
    
    @app.route('/api/mel/generate/stream', methods=['POST'])
    def generate_mel_plan_stream():
        """Stream MEL plan generation with thinking steps and RAG sources"""
        def generate():
            try:
                data = request.get_json()
                
                if not data:
                    yield f"data: {json.dumps({'type': 'error', 'message': 'No data provided'})}\n\n"
                    return
                
                program_info = {
                    'program_name': data.get('program_name', ''),
                    'description': data.get('description', ''),
                    'objectives': data.get('objectives', []),
                    'duration': data.get('duration', ''),
                    'location': data.get('location', ''),
                    'target_beneficiaries': data.get('target_beneficiaries', ''),
                    'budget': data.get('budget', ''),
                    'sectors': data.get('sectors', []),
                    'organizations': data.get('organizations', [])
                }
                
                if not program_info['program_name'] or not program_info['description']:
                    yield f"data: {json.dumps({'type': 'error', 'message': 'Program name and description are required'})}\n\n"
                    return
                
                # Step 1: Search for relevant similar programs and MEL plan examples using RAG
                yield f"data: {json.dumps({'type': 'status', 'message': 'Searching knowledge base for similar programs and MEL plan examples...'})}\n\n"
                
                # Build natural language search query (similar to chat feature)
                # This mimics how the chat feature builds queries that work well
                query_parts = []
                
                # Extract program name and potentially location from it
                program_name = program_info.get('program_name', '').strip()
                
                # Add program name - clean it up if it contains location
                if program_name:
                    # If program name already contains location info, use it as-is
                    query_parts.append(program_name)
                
                # Add description keywords if available (and different from program name)
                if program_info.get('description'):
                    desc_text = program_info['description'].strip()[:200]
                    # Only add if it's different from program name to avoid duplication
                    if desc_text.lower() != program_name.lower():
                        query_parts.append(desc_text)
                
                # Add sectors - very important for matching similar programs
                if program_info.get('sectors'):
                    sectors = [s.strip() for s in program_info['sectors'] if s.strip()]
                    query_parts.extend(sectors)
                
                # Add location - critical for finding similar programs
                location = program_info.get('location', '').strip()
                if location:
                    # Only add if not already in program name/description
                    location_lower = location.lower()
                    existing_text = " ".join(query_parts).lower()
                    if location_lower not in existing_text:
                        query_parts.append(location)
                
                # Build natural language query - remove duplicates
                unique_parts = []
                seen_words = set()
                for part in query_parts:
                    # Split part into words and check if we've seen key words
                    words = part.lower().split()
                    # Check if this part adds new meaningful words
                    new_words = [w for w in words if w not in seen_words and len(w) > 2]
                    if new_words:
                        unique_parts.append(part)
                        seen_words.update([w.lower() for w in words if len(w) > 2])
                
                search_query = " ".join(unique_parts).strip() if unique_parts else " ".join(query_parts).strip()
                
                # If query is too short or empty, build a fallback
                if not search_query or len(search_query.split()) < 2:
                    # Use program name as base
                    if program_name:
                        search_query = program_name
                    # Add location if available
                    if location and location.lower() not in search_query.lower():
                        search_query = f"{search_query} {location}".strip()
                    # Add generic terms if still too short
                    if len(search_query.split()) < 3:
                        search_query = f"{search_query} program".strip()
                
                # Clean up the query - remove extra spaces
                search_query = " ".join(search_query.split())
                
                # Also try a more specific MEL-focused query
                mel_focused_query = None
                if program_info['sectors'] or program_info['location']:
                    mel_query_parts = []
                    if program_info['program_name']:
                        mel_query_parts.append(program_info['program_name'])
                    if program_info['sectors']:
                        mel_query_parts.extend(program_info['sectors'])
                    if program_info['location']:
                        mel_query_parts.append(program_info['location'])
                    mel_query_parts.append("MEL plan monitoring evaluation")
                    mel_focused_query = " ".join(mel_query_parts)
                
                # Build improved search queries using LLM
                queries_to_run = []
                try:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Generating optimized search queries from program information...'})}\n\n"
                    improved_queries = build_improved_search_queries(program_info, call_nova_pro)
                    for q in improved_queries:
                        q_clean = (q or '').strip()
                        if q_clean and q_clean not in queries_to_run:
                            queries_to_run.append(q_clean)
                    print(f"DEBUG MEL Agent: Generated {len(queries_to_run)} optimized queries")
                except Exception as e:
                    print(f"DEBUG MEL Agent: Failed to build improved queries: {e}")
                
                # Add fallback queries
                for candidate in [search_query, mel_focused_query]:
                    if candidate and candidate not in queries_to_run:
                        queries_to_run.append(candidate)
                
                if not queries_to_run:
                    queries_to_run.append(search_query or program_info.get('program_name', 'program'))
                
                # Debug: Log the search query set and program info
                print(f"=" * 80)
                print(f"DEBUG MEL Agent - Program Info:")
                print(f"  Program Name: {program_info.get('program_name')}")
                print(f"  Description: {program_info.get('description')[:100] if program_info.get('description') else 'None'}")
                print(f"  Location: {program_info.get('location')}")
                print(f"  Sectors: {program_info.get('sectors')}")
                print(f"  Queries to run ({len(queries_to_run)}): {queries_to_run}")
                print(f"=" * 80)
                
                # Initialize relevant_chunks before try block
                relevant_chunks = []
                
                # Retrieve relevant documents using hybrid retrieval (like chat feature uses top_k=100)
                try:
                    relevant_chunks = []
                    for idx, query in enumerate(queries_to_run, 1):
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Searching knowledge base (query {idx}/{len(queries_to_run)}): {query[:80]}...'})}\n\n"
                    
                        filters = filter_extractor.extract_filters_from_query(query)
                        
                    if filters:
                        filters_info = []
                        for key, value in filters.items():
                            if isinstance(value, list):
                                filters_info.append(f"{key}: {', '.join(map(str, value))}")
                            else:
                                filters_info.append(f"{key}: {value}")
                        filters_str = "; ".join(filters_info)
                        print(f"DEBUG MEL Agent: Query '{query}' filters -> {filters_str}")
                    else:
                        print(f"DEBUG MEL Agent: Query '{query}' has no filters")
                    
                    retrieval_results = retrieval_system.method5_hybrid_current(
                            query=query,
                            filters=filters,
                            top_k=100
                        )
                        
                    if retrieval_results and 'results' in retrieval_results:
                            relevant_chunks.extend(retrieval_results['results'])
                            print(f"DEBUG MEL Agent: Query '{query}' returned {len(retrieval_results['results'])} chunks")
                    
                    # If still no results, try without filters on primary query
                    if len(relevant_chunks) == 0 and queries_to_run:
                        primary_query = queries_to_run[0]
                        yield f"data: {json.dumps({'type': 'status', 'message': 'Expanding search without filters to find any relevant programs...'})}\n\n"
                        retrieval_results = retrieval_system.method5_hybrid_current(
                            query=primary_query,
                            filters=None,
                            top_k=100
                        )
                        if retrieval_results and 'results' in retrieval_results:
                            relevant_chunks.extend(retrieval_results['results'])
                            print(f"DEBUG MEL Agent: Filterless query returned {len(retrieval_results['results'])} chunks")
                    
                    print(f"DEBUG MEL Agent: Found total {len(relevant_chunks)} relevant chunks across queries")
                    
                    if len(relevant_chunks) > 0:
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Found {len(relevant_chunks)} relevant documents about similar programs in knowledge base'})}\n\n"
                    else:
                        yield f"data: {json.dumps({'type': 'status', 'message': 'No similar programs found, using industry best practices framework'})}\n\n"
                        
                except Exception as e:
                    import traceback
                    error_details = traceback.format_exc()
                    print(f"ERROR in MEL Agent retrieval: {e}")
                    print(f"ERROR TRACEBACK: {error_details}")
                    relevant_chunks = []
                    yield f"data: {json.dumps({'type': 'status', 'message': f'Search error: {str(e)}. Continuing with best practices framework...'})}\n\n"
                
                # Step 2: Analyze retrieved documents
                yield f"data: {json.dumps({'type': 'status', 'message': 'Analyzing retrieved MEL plan examples...'})}\n\n"
                
                # Build context from retrieved chunks
                context_parts = []
                sources = []
                
                if relevant_chunks:
                    unique_sources = {}
                    # Process up to 100 chunks (like chat feature does)
                    for i, chunk in enumerate(relevant_chunks[:100]):
                        metadata = chunk.get('metadata', {})
                        s3_key = metadata.get('s3_key')
                        title = metadata.get('title', f'Document {i+1}')
                        text = chunk.get('text', '')
                        score = chunk.get('score', 0)
                        
                        # Group by document
                        doc_key = s3_key if s3_key else title
                        if doc_key not in unique_sources:
                            unique_sources[doc_key] = {
                                'id': len(unique_sources) + 1,
                                'title': title,
                                'excerpt': text[:300],
                                'score': score,
                                's3_key': s3_key,
                                'url': generate_presigned_url(s3_key) if s3_key else None,
                                'chunks': [text]
                            }
                        else:
                            unique_sources[doc_key]['chunks'].append(text)
                            if score > unique_sources[doc_key]['score']:
                                unique_sources[doc_key]['score'] = score
                    
                    # Convert to list and sort by score
                    sources = sorted(unique_sources.values(), key=lambda x: x['score'], reverse=True)
                    
                    print(f"DEBUG MEL Agent: Processed {len(sources)} unique sources after deduplication")
                    
                    # Build context text from chunks with source numbering
                    # Re-number sources to match what will be displayed to users (1, 2, 3...)
                    for idx, source in enumerate(sources[:10], 1):  # Use top 10 sources, numbered 1-10
                        source['display_id'] = idx  # Store display ID for citations
                        source_text = "\n\n".join(source['chunks'][:3])  # Use first 3 chunks per source
                        # Label with source number that matches what users will see
                        context_parts.append(f"[Source {idx}] {source['title']}\n{source_text}\n\n(This document (Source {idx}) contains information about a similar program, MEL plan, or project. When you use data, indicators, baselines, targets, or methods from this document in the MEL plan, cite it as [Source {idx}] or [{idx}]. For example: 'Baseline: 30% [Source 1]' or 'Target: 25% [{2}]').")
                    
                    context = "\n\n---\n\n".join(context_parts)
                    # Add source mapping for reference
                    source_mapping = "\n\nSOURCE REFERENCE GUIDE:\n" + "\n".join([f"[{s['display_id']}] {s['title']}" for s in sources[:10]])
                    context = context + source_mapping
                    yield f"data: {json.dumps({'type': 'status', 'message': f'Analyzed {len(sources)} documents about similar programs and MEL plans from knowledge base'})}\n\n"
                else:
                    context = ""
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Using industry-standard MEL framework (USAID, UN, World Bank)'})}\n\n"
                
                # Step 2b: Extract structured data from sources
                extracted_data = {}
                if sources:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Extracting indicators, baselines, and methods from similar program documents...'})}\n\n"
                    try:
                        extracted_data = extract_data_from_sources(sources, program_info, call_nova_pro)
                        summary_parts = []
                        if extracted_data.get('indicators'):
                            summary_parts.append(f"{len(extracted_data['indicators'])} indicators")
                        if extracted_data.get('data_collection_methods'):
                            summary_parts.append(f"{len(extracted_data['data_collection_methods'])} data methods")
                        if extracted_data.get('evaluation_approaches'):
                            summary_parts.append(f"{len(extracted_data['evaluation_approaches'])} evaluation approaches")
                        summary = ", ".join(summary_parts) if summary_parts else "no structured data"
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Extracted {summary} from similar programs'})}\n\n"
                    except Exception as e:
                        print(f"ERROR extracting structured data: {e}")
                        extracted_data = {}
                        yield f"data: {json.dumps({'type': 'status', 'message': 'Could not extract structured data from sources. Continuing with context only.'})}\n\n"
                else:
                    extracted_data = {}
                
                # Step 3: Generate MEL plan structure using similar project examples
                if sources:
                    yield f"data: {json.dumps({'type': 'status', 'message': f'Using insights from {len(sources)} similar program documents to inform MEL plan structure...'})}\n\n"
                else:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Generating comprehensive MEL plan structure using best practices...'})}\n\n"
                
                mel_plan = None
                multi_step_statuses: List[str] = []
                
                if USE_MULTI_STEP_MEL:
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Running multi-step MEL plan generation (5 phases)...'})}\n\n"
                    try:
                        def record_multi_step_status(message: str):
                            multi_step_statuses.append(message)
                        
                        mel_plan = generate_mel_plan_multi_step(
                            program_info,
                            sources,
                            extracted_data,
                            call_nova_pro,
                            record_multi_step_status
                        )
                        for idx, status_msg in enumerate(multi_step_statuses, 1):
                            yield f"data: {json.dumps({'type': 'status', 'message': f'Multi-step phase {idx}: {status_msg}'})}\n\n"
                    except Exception as e:
                        import traceback
                        traceback.print_exc()
                        mel_plan = None
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Multi-step generation error: {e}. Falling back to classic method...'})}\n\n"
                
                if mel_plan is None:
                    # Build comprehensive prompt for classic generation
                    mel_prompt = build_mel_generation_prompt(program_info, context, sources)
                    
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Generating MEL plan using classic single-step method...'})}\n\n"
                    
                    system_prompt = """You are an expert MEL consultant with extensive experience in creating Monitoring, Evaluation, and Learning plans for international development programs. You follow USAID, UN, and World Bank standards. You create practical, comprehensive, and actionable MEL plans."""
                    
                    mel_plan_json = call_nova_pro(
                        mel_prompt,
                        system_prompt=system_prompt,
                        max_tokens=8192,
                        temperature=0.7
                    )
                    
                    yield f"data: {json.dumps({'type': 'status', 'message': 'Finalizing MEL plan...'})}\n\n"
                    
                    # Parse JSON response with repair if needed
                    try:
                        mel_plan_clean = mel_plan_json.strip()
                        if mel_plan_clean.startswith("```json"):
                            mel_plan_clean = mel_plan_clean[7:]
                        elif mel_plan_clean.startswith("```"):
                            mel_plan_clean = mel_plan_clean[3:]
                        if mel_plan_clean.endswith("```"):
                            mel_plan_clean = mel_plan_clean[:-3]
                        mel_plan_clean = mel_plan_clean.strip()
                        
                        import re
                        json_match = re.search(r'\{.*\}', mel_plan_clean, re.DOTALL)
                        if json_match:
                            mel_plan = json.loads(json_match.group())
                        else:
                            mel_plan = json.loads(mel_plan_clean)
                    except json.JSONDecodeError as e:
                        print(f"ERROR parsing MEL plan JSON: {e}")
                        repaired_json = repair_json(mel_plan_json, call_nova_pro)
                        try:
                            mel_plan = json.loads(repaired_json)
                        except Exception as repair_error:
                            yield f"data: {json.dumps({'type': 'error', 'message': f'Error parsing MEL plan JSON: {repair_error}'})}\n\n"
                            return
                
                mel_plan = fill_missing_sections(mel_plan, program_info, extracted_data, call_nova_pro)
                mel_plan = ensure_learning_studies(mel_plan)
                mel_plan = ensure_evaluation_timelines(mel_plan)
                mel_plan = populate_data_collection_timeline(mel_plan)
                mel_plan = populate_reflection_process(mel_plan)
                mel_plan = fill_missing_indicators(mel_plan, program_info, call_nova_pro)
                mel_plan = rewrite_duplicate_indicators(mel_plan, program_info, call_nova_pro)
                mel_plan = fill_missing_indicators(mel_plan, program_info, call_nova_pro)
                mel_plan = autofill_budget_total(mel_plan)
                mel_plan = format_budget_percentages(mel_plan)
                mel_plan = fill_risk_mitigations(mel_plan, call_nova_pro)
                mel_plan = fill_risk_details(mel_plan, call_nova_pro)
                mel_plan = fill_role_organizations(mel_plan, program_info, call_nova_pro)
                mel_plan = replace_na_placeholders(mel_plan)
                
                # Add metadata
                mel_plan['metadata'] = {
                    'generated_date': datetime.now().isoformat(),
                    'program_name': program_info['program_name'],
                    'version': '1.0'
                }
                
                # Generate formatted text
                formatted_text = generate_mel_plan_pdf(mel_plan)
                
                # Ensure sources is always a list (even if empty)
                if not sources:
                    sources = []
                
                # Debug: Log sources being sent
                print(f"DEBUG: Sending {len(sources)} sources with MEL plan")
                for i, source in enumerate(sources[:3]):  # Log first 3
                    print(f"  Source {i+1}: {source.get('title', 'No title')} (score: {source.get('score', 0)})")
                
                # Send final MEL plan with sources
                yield f"data: {json.dumps({'type': 'mel_plan', 'mel_plan': mel_plan, 'formatted_text': formatted_text, 'sources': sources})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                
            except Exception as e:
                import traceback
                traceback.print_exc()
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
        
        return Response(stream_with_context(generate()), mimetype='text/event-stream')
    
    @app.route('/api/mel/generate', methods=['POST'])
    def generate_mel_plan():
        """
        Generate a comprehensive MEL plan (non-streaming, for backward compatibility)
        
        Request JSON:
        {
            "program_name": "...",
            "description": "...",
            "objectives": [...],
            "duration": "...",
            "location": "...",
            "target_beneficiaries": "...",
            "budget": "...",
            "sectors": [...],
            "organizations": [...]
        }
        
        Response JSON:
        {
            "success": true,
            "mel_plan": {...},
            "formatted_text": "..."
        }
        """
        try:
            data = request.get_json()
            
            if not data:
                return jsonify({
                    'success': False,
                    'error': 'No data provided'
                }), 400
            
            # Validate required fields
            if not data.get('program_name'):
                return jsonify({
                    'success': False,
                    'error': 'program_name is required'
                }), 400
            
            # Build improved queries
            try:
                queries = build_improved_search_queries(data, call_nova_pro)
                queries = [q for q in queries if q]
            except Exception as e:
                print(f"DEBUG MEL Agent (non-streaming): Failed to build improved queries: {e}")
                queries = []
            
            if not queries:
                fallback_query = data.get('program_name') or data.get('description', '')[:100]
                queries = [fallback_query] if fallback_query else ['MEL plan']
            
            # Retrieve relevant chunks
            relevant_chunks = []
            for query in queries:
                filters = filter_extractor.extract_filters_from_query(query)
                retrieval_results = retrieval_system.method5_hybrid_current(
                    query=query,
                    filters=filters,
                    top_k=100
                )
                if retrieval_results and 'results' in retrieval_results:
                    relevant_chunks.extend(retrieval_results['results'])
            
            if len(relevant_chunks) == 0:
                primary_query = queries[0]
                retrieval_results = retrieval_system.method5_hybrid_current(
                    query=primary_query,
                    filters=None,
                    top_k=100
                )
                if retrieval_results and 'results' in retrieval_results:
                    relevant_chunks.extend(retrieval_results['results'])
            
            # Build sources and context (reuse logic from streaming endpoint)
            sources = []
            context = ""
            if relevant_chunks:
                unique_sources = {}
                for i, chunk in enumerate(relevant_chunks[:100]):
                    metadata = chunk.get('metadata', {})
                    s3_key = metadata.get('s3_key')
                    title = metadata.get('title', f'Document {i+1}')
                    text = chunk.get('text', '')
                    score = chunk.get('score', 0)
                    
                    doc_key = s3_key if s3_key else title
                    if doc_key not in unique_sources:
                        unique_sources[doc_key] = {
                            'id': len(unique_sources) + 1,
                            'title': title,
                            'excerpt': text[:300],
                            'score': score,
                            's3_key': s3_key,
                            'url': generate_presigned_url(s3_key) if s3_key else None,
                            'chunks': [text]
                        }
                    else:
                        unique_sources[doc_key]['chunks'].append(text)
                        if score > unique_sources[doc_key]['score']:
                            unique_sources[doc_key]['score'] = score
                
                sources = sorted(unique_sources.values(), key=lambda x: x['score'], reverse=True)
                
                context_parts = []
                for idx, source in enumerate(sources[:10], 1):
                    source['display_id'] = idx
                    source_text = "\n\n".join(source['chunks'][:3])
                    context_parts.append(f"[Source {idx}] {source['title']}\n{source_text}\n\n(This document (Source {idx}) contains information about a similar program. Cite it as [{idx}] when using its data.)")
                
                source_mapping = "\n\nSOURCE REFERENCE GUIDE:\n" + "\n".join([f"[{s['display_id']}] {s['title']}" for s in sources[:10]])
                context = "\n\n---\n\n".join(context_parts) + source_mapping
            
            # Extract structured data
            extracted_data = {}
            if sources:
                try:
                    extracted_data = extract_data_from_sources(sources, data, call_nova_pro)
                except Exception as e:
                    print(f"DEBUG MEL Agent (non-streaming): Failed to extract data: {e}")
                    extracted_data = {}
            
            # Generate MEL plan (multi-step preferred)
            mel_plan = None
            if USE_MULTI_STEP_MEL:
                try:
                    mel_plan = generate_mel_plan_multi_step(
                        data,
                        sources,
                        extracted_data,
                        call_nova_pro
                    )
                except Exception as e:
                    print(f"DEBUG MEL Agent (non-streaming): Multi-step generation failed: {e}")
                    mel_plan = None
            
            if mel_plan is None:
                mel_plan = generate_mel_plan_template(data)
            
            mel_plan = fill_missing_sections(mel_plan, data, extracted_data, call_nova_pro)
            mel_plan = ensure_learning_studies(mel_plan)
            mel_plan = ensure_evaluation_timelines(mel_plan)
            mel_plan = populate_data_collection_timeline(mel_plan)
            mel_plan = populate_reflection_process(mel_plan)
            mel_plan = fill_missing_indicators(mel_plan, data, call_nova_pro)
            mel_plan = rewrite_duplicate_indicators(mel_plan, data, call_nova_pro)
            mel_plan = fill_missing_indicators(mel_plan, data, call_nova_pro)
            mel_plan = autofill_budget_total(mel_plan)
            mel_plan = format_budget_percentages(mel_plan)
            mel_plan = fill_risk_mitigations(mel_plan, call_nova_pro)
            mel_plan = fill_risk_details(mel_plan, call_nova_pro)
            mel_plan = fill_role_organizations(mel_plan, data, call_nova_pro)
            mel_plan = replace_na_placeholders(mel_plan)
            
            # Generate formatted text version
            formatted_text = generate_mel_plan_pdf(mel_plan)
            
            return jsonify({
                'success': True,
                'mel_plan': mel_plan,
                'formatted_text': formatted_text
            })
            
        except Exception as e:
            print(f"Error in generate_mel_plan: {e}")
            import traceback
            traceback.print_exc()
            return jsonify({
                'success': False,
                'error': str(e)
            }), 500
    
    @app.route('/api/mel/format', methods=['POST'])
    def format_mel_plan():
        """
        Format an existing MEL plan to text/PDF format
        
        Request JSON:
        {
            "mel_plan": {...}
        }
        
        Response JSON:
        {
            "success": true,
            "formatted_text": "..."
        }
        """
        try:
            data = request.get_json()
            
            if not data or 'mel_plan' not in data:
                return jsonify({
                    'success': False,
                    'error': 'mel_plan is required'
                }), 400
            
            mel_plan = data['mel_plan']
            formatted_text = generate_mel_plan_pdf(mel_plan)
            
            return jsonify({
                'success': True,
                'formatted_text': formatted_text
            })
            
        except Exception as e:
            print(f"Error in format_mel_plan: {e}")
            return jsonify({
                'success': False,
                'error': str(e)
            }), 500
    
    @app.route('/api/mel/health', methods=['GET'])
    def mel_health_check():
        """Health check endpoint for MEL Agent"""
        return jsonify({
            'success': True,
            'status': 'healthy',
            'service': 'MEL Agent API',
            'endpoints': {
                'generate': '/api/mel/generate',
                'format': '/api/mel/format',
                'health': '/api/mel/health'
            }
        })


if __name__ == '__main__':
    print("MEL Agent API - Standalone mode not supported")
    print("Import this module and call register_mel_agent_routes(app)")

