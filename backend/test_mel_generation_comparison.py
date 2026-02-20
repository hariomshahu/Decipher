#!/usr/bin/env python3
"""
Test Script: Compare Old vs New MEL Plan Generation

This script tests both the old (single-step) and new (multi-step) MEL plan
generation methods and compares:
- Generation success rate
- JSON parsing reliability
- Source citation quality
- Plan completeness
- Generation time
- Output quality metrics
"""

import os
import json
import time
import traceback
from datetime import datetime
from typing import Dict, List, Tuple
from dotenv import load_dotenv

# Import old method functions
try:
    from mel_agent_api import (
        call_nova_pro,
        build_mel_generation_prompt,
        generate_mel_plan_pdf,
        retrieval_system,
        filter_extractor,
        generate_presigned_url
    )
except ImportError as e:
    print(f"Warning: Could not import from mel_agent_api: {e}")
    print("Make sure you're running from the correct directory")
    raise

# Import new method functions
try:
    from mel_agent_improvements import (
        extract_data_from_sources,
        build_improved_search_queries,
        generate_mel_plan_multi_step,
        repair_json
    )
except ImportError as e:
    print(f"Warning: Could not import from mel_agent_improvements: {e}")
    print("Make sure mel_agent_improvements.py exists in the same directory")
    raise

load_dotenv()


# Test program cases
TEST_PROGRAMS = [
    {
        "name": "Health Program - Basic",
        "program_info": {
            "program_name": "Rural Health Improvement Initiative",
            "description": "A comprehensive health program focused on reducing maternal and child mortality in rural areas through improved healthcare access and community health worker training.",
            "objectives": [
                "Reduce maternal mortality by 30%",
                "Increase vaccination coverage to 90%",
                "Train 500 community health workers"
            ],
            "duration": "3 years (2024-2027)",
            "location": "Kenya, Tanzania, Uganda",
            "target_beneficiaries": "Rural women and children under 5",
            "budget": "$2.5 million USD",
            "sectors": ["Health", "Community Development"],
            "organizations": ["Ministry of Health", "Local NGOs"]
        }
    },
    {
        "name": "Education Program - Detailed",
        "program_info": {
            "program_name": "Girls' Education Empowerment Program",
            "description": "Program to improve girls' access to quality education through scholarships, teacher training, and community engagement in underserved regions.",
            "objectives": [
                "Increase girls' enrollment by 40%",
                "Improve learning outcomes by 25%",
                "Train 200 teachers in gender-sensitive pedagogy"
            ],
            "duration": "4 years (2024-2028)",
            "location": "Ethiopia, Somalia",
            "target_beneficiaries": "Girls aged 6-18, teachers, school administrators",
            "budget": "$3.2 million USD",
            "sectors": ["Education", "Gender"],
            "organizations": ["Ministry of Education", "UNICEF", "Local Education NGOs"]
        }
    },
    {
        "name": "Agriculture Program - Minimal Info",
        "program_info": {
            "program_name": "Sustainable Farming Initiative",
            "description": "Supporting smallholder farmers with sustainable agricultural practices.",
            "objectives": ["Increase crop yields"],
            "duration": "",
            "location": "Ghana",
            "target_beneficiaries": "Smallholder farmers",
            "budget": "",
            "sectors": ["Agriculture"],
            "organizations": []
        }
    }
]


def retrieve_sources_old_method(program_info: Dict) -> Tuple[List[Dict], str]:
    """Retrieve sources using old method (from mel_agent_api.py)"""
    query_parts = []
    
    program_name = program_info.get('program_name', '').strip()
    if program_name:
        query_parts.append(program_name)
    
    if program_info.get('description'):
        desc_text = program_info['description'].strip()[:200]
        if desc_text.lower() != program_name.lower():
            query_parts.append(desc_text)
    
    if program_info.get('sectors'):
        sectors = [s.strip() for s in program_info['sectors'] if s.strip()]
        query_parts.extend(sectors)
    
    location = program_info.get('location', '').strip()
    if location:
        location_lower = location.lower()
        existing_text = " ".join(query_parts).lower()
        if location_lower not in existing_text:
            query_parts.append(location)
    
    search_query = " ".join(query_parts).strip()
    if not search_query or len(search_query.split()) < 2:
        if program_name:
            search_query = program_name
        if location and location.lower() not in search_query.lower():
            search_query = f"{search_query} {location}".strip()
        if len(search_query.split()) < 3:
            search_query = f"{search_query} program".strip()
    
    search_query = " ".join(search_query.split())
    
    # Retrieve documents
    try:
        filters = filter_extractor.extract_filters_from_query(search_query)
        retrieval_results = retrieval_system.method5_hybrid_current(
            query=search_query,
            filters=filters,
            top_k=100
        )
        
        if not retrieval_results:
            return [], ""
        
        relevant_chunks = retrieval_results.get('results', [])
        
        # Process chunks into sources (old method)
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
        
        # Build context (old method - first 3 chunks per source)
        context_parts = []
        for idx, source in enumerate(sources[:10], 1):
            source['display_id'] = idx
            source_text = "\n\n".join(source['chunks'][:3])
            context_parts.append(f"[Source {idx}] {source['title']}\n{source_text}")
        
        context = "\n\n---\n\n".join(context_parts)
        
        return sources[:10], context
        
    except Exception as e:
        print(f"Error in old method retrieval: {e}")
        return [], ""


def generate_old_method(program_info: Dict, sources: List[Dict], context: str) -> Dict:
    """Generate MEL plan using old (single-step) method"""
    mel_prompt = build_mel_generation_prompt(program_info, context, sources)
    
    system_prompt = """You are an expert MEL consultant with extensive experience in creating Monitoring, Evaluation, and Learning plans for international development programs. You follow USAID, UN, and World Bank standards. You create practical, comprehensive, and actionable MEL plans."""
    
    mel_plan_json = call_nova_pro(
        mel_prompt,
        system_prompt=system_prompt,
        max_tokens=8192,
        temperature=0.7
    )
    
    # Parse JSON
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
    
    mel_plan['metadata'] = {
        'generated_date': datetime.now().isoformat(),
        'program_name': program_info['program_name'],
        'version': '1.0',
        'generation_method': 'old_single_step'
    }
    
    return mel_plan


def generate_new_method(program_info: Dict, sources: List[Dict]) -> Dict:
    """Generate MEL plan using new (multi-step) method"""
    # Step 1: Extract data from sources
    extracted_data = extract_data_from_sources(sources, program_info, call_nova_pro)
    
    # Step 2: Generate using multi-step approach
    status_messages = []
    def yield_status(msg):
        status_messages.append(msg)
        print(f"  [NEW] {msg}")
    
    mel_plan = generate_mel_plan_multi_step(
        program_info, sources, extracted_data, 
        call_nova_pro, yield_status
    )
    
    return mel_plan


def analyze_plan_quality(mel_plan: Dict, method_name: str) -> Dict:
    """Analyze the quality of a generated MEL plan"""
    metrics = {
        'method': method_name,
        'has_executive_summary': bool(mel_plan.get('executive_summary')),
        'has_program_overview': bool(mel_plan.get('program_overview')),
        'has_theory_of_change': bool(mel_plan.get('theory_of_change')),
        'has_logical_framework': bool(mel_plan.get('logical_framework')),
        'has_indicators': bool(mel_plan.get('indicators')),
        'has_data_collection': bool(mel_plan.get('data_collection')),
        'has_evaluation_plan': bool(mel_plan.get('evaluation_plan')),
        'has_budget': bool(mel_plan.get('budget')),
        'has_risks': bool(mel_plan.get('risks_and_mitigation')),
        'num_indicators': len(mel_plan.get('indicators', [])),
        'num_data_methods': len(mel_plan.get('data_collection', {}).get('methods', [])),
        'num_risks': len(mel_plan.get('risks_and_mitigation', [])),
        'citation_count': 0,
        'sections_with_citations': 0
    }
    
    # Count citations
    plan_str = json.dumps(mel_plan)
    
    # Look for citation patterns [X], [Source X], [{X}]
    import re
    citation_patterns = [
        r'\[(\d+)\]',  # [1], [2], etc.
        r'\[Source\s+(\d+)\]',  # [Source 1]
        r'\[\{(\d+)\}\]'  # [{1}]
    ]
    
    citations_found = set()
    for pattern in citation_patterns:
        matches = re.findall(pattern, plan_str)
        citations_found.update(matches)
    
    metrics['citation_count'] = len(citations_found)
    
    # Check which sections have citations
    sections_to_check = [
        ('indicators', 'indicators'),
        ('data_collection', 'data_collection'),
        ('evaluation_plan', 'evaluation_plan'),
        ('budget', 'budget')
    ]
    
    for section_key, section_name in sections_to_check:
        section_data = mel_plan.get(section_key, {})
        section_str = json.dumps(section_data)
        if any(re.search(pattern, section_str) for pattern in citation_patterns):
            metrics['sections_with_citations'] += 1
    
    # Calculate completeness score (0-100)
    required_sections = [
        'executive_summary', 'program_overview', 'theory_of_change',
        'logical_framework', 'indicators', 'data_collection',
        'evaluation_plan', 'budget', 'risks_and_mitigation'
    ]
    present_sections = sum(1 for section in required_sections if mel_plan.get(section))
    metrics['completeness_score'] = int((present_sections / len(required_sections)) * 100)
    
    return metrics


def run_comparison_test(test_program: Dict) -> Dict:
    """Run comparison test for a single program"""
    program_name = test_program['name']
    program_info = test_program['program_info']
    
    print(f"\n{'='*80}")
    print(f"Testing: {program_name}")
    print(f"{'='*80}")
    
    results = {
        'program_name': program_name,
        'program_info': program_info,
        'old_method': {},
        'new_method': {},
        'comparison': {}
    }
    
    # Test OLD METHOD
    print(f"\n[OLD METHOD] Starting generation...")
    old_start_time = time.time()
    old_success = False
    old_plan = None
    old_error = None
    
    try:
        # Retrieve sources
        print("  Retrieving sources...")
        old_sources, old_context = retrieve_sources_old_method(program_info)
        print(f"  Found {len(old_sources)} sources")
        
        # Generate plan
        print("  Generating MEL plan...")
        old_plan = generate_old_method(program_info, old_sources, old_context)
        old_success = True
        print("  ✓ Generation successful")
        
    except Exception as e:
        old_error = str(e)
        print(f"  ✗ Generation failed: {e}")
        traceback.print_exc()
    
    old_end_time = time.time()
    old_duration = old_end_time - old_start_time
    
    results['old_method'] = {
        'success': old_success,
        'duration': old_duration,
        'error': old_error,
        'plan': old_plan,
        'sources_count': len(old_sources) if 'old_sources' in locals() else 0
    }
    
    if old_plan:
        results['old_method']['quality'] = analyze_plan_quality(old_plan, 'old')
    
    # Test NEW METHOD
    print(f"\n[NEW METHOD] Starting generation...")
    new_start_time = time.time()
    new_success = False
    new_plan = None
    new_error = None
    
    try:
        # Retrieve sources (using improved query generation)
        print("  Generating optimized queries...")
        queries = build_improved_search_queries(program_info, call_nova_pro)
        print(f"  Generated {len(queries)} queries: {queries[:2]}...")
        
        # Get sources from first query (for now)
        print("  Retrieving sources...")
        new_sources, _ = retrieve_sources_old_method(program_info)  # Reuse retrieval logic
        print(f"  Found {len(new_sources)} sources")
        
        # Extract data from sources
        print("  Extracting data from sources...")
        extracted_data = extract_data_from_sources(new_sources, program_info, call_nova_pro)
        print(f"  Extracted: {len(extracted_data.get('indicators', []))} indicators, "
              f"{len(extracted_data.get('data_collection_methods', []))} methods")
        
        # Generate plan using multi-step
        print("  Generating MEL plan (multi-step)...")
        new_plan = generate_new_method(program_info, new_sources)
        new_success = True
        print("  ✓ Generation successful")
        
    except Exception as e:
        new_error = str(e)
        print(f"  ✗ Generation failed: {e}")
        traceback.print_exc()
    
    new_end_time = time.time()
    new_duration = new_end_time - new_start_time
    
    results['new_method'] = {
        'success': new_success,
        'duration': new_duration,
        'error': new_error,
        'plan': new_plan,
        'sources_count': len(new_sources) if 'new_sources' in locals() else 0,
        'extracted_data_keys': list(extracted_data.keys()) if 'extracted_data' in locals() else []
    }
    
    if new_plan:
        results['new_method']['quality'] = analyze_plan_quality(new_plan, 'new')
    
    # COMPARISON
    if old_plan and new_plan:
        print(f"\n[COMPARISON]")
        old_quality = results['old_method']['quality']
        new_quality = results['new_method']['quality']
        
        comparison = {
            'time_difference': new_duration - old_duration,
            'time_improvement_pct': ((old_duration - new_duration) / old_duration * 100) if old_duration > 0 else 0,
            'completeness_diff': new_quality['completeness_score'] - old_quality['completeness_score'],
            'indicators_diff': new_quality['num_indicators'] - old_quality['num_indicators'],
            'citations_diff': new_quality['citation_count'] - old_quality['citation_count'],
            'sections_with_citations_diff': new_quality['sections_with_citations'] - old_quality['sections_with_citations']
        }
        
        results['comparison'] = comparison
        
        print(f"  Time: Old={old_duration:.2f}s, New={new_duration:.2f}s, Diff={comparison['time_difference']:.2f}s")
        print(f"  Completeness: Old={old_quality['completeness_score']}%, New={new_quality['completeness_score']}%")
        print(f"  Indicators: Old={old_quality['num_indicators']}, New={new_quality['num_indicators']}")
        print(f"  Citations: Old={old_quality['citation_count']}, New={new_quality['citation_count']}")
    
    return results


def generate_report(all_results: List[Dict]) -> str:
    """Generate a comparison report"""
    report_lines = []
    report_lines.append("=" * 80)
    report_lines.append("MEL PLAN GENERATION: OLD vs NEW METHOD COMPARISON REPORT")
    report_lines.append("=" * 80)
    report_lines.append(f"Generated: {datetime.now().isoformat()}")
    report_lines.append("")
    
    # Summary statistics
    old_success_count = sum(1 for r in all_results if r['old_method'].get('success'))
    new_success_count = sum(1 for r in all_results if r['new_method'].get('success'))
    
    old_total_time = sum(r['old_method'].get('duration', 0) for r in all_results)
    new_total_time = sum(r['new_method'].get('duration', 0) for r in all_results)
    
    report_lines.append("SUMMARY STATISTICS")
    report_lines.append("-" * 80)
    report_lines.append(f"Total Tests: {len(all_results)}")
    report_lines.append(f"Old Method Success Rate: {old_success_count}/{len(all_results)} ({old_success_count/len(all_results)*100:.1f}%)")
    report_lines.append(f"New Method Success Rate: {new_success_count}/{len(all_results)} ({new_success_count/len(all_results)*100:.1f}%)")
    report_lines.append(f"Old Method Avg Time: {old_total_time/len(all_results):.2f}s")
    report_lines.append(f"New Method Avg Time: {new_total_time/len(all_results):.2f}s")
    report_lines.append("")
    
    # Detailed results
    for i, result in enumerate(all_results, 1):
        report_lines.append(f"TEST {i}: {result['program_name']}")
        report_lines.append("-" * 80)
        
        # Old method
        old = result['old_method']
        report_lines.append(f"OLD METHOD:")
        report_lines.append(f"  Success: {old.get('success', False)}")
        report_lines.append(f"  Duration: {old.get('duration', 0):.2f}s")
        if old.get('error'):
            report_lines.append(f"  Error: {old['error']}")
        if old.get('quality'):
            q = old['quality']
            report_lines.append(f"  Completeness: {q['completeness_score']}%")
            report_lines.append(f"  Indicators: {q['num_indicators']}")
            report_lines.append(f"  Citations: {q['citation_count']}")
        
        # New method
        new = result['new_method']
        report_lines.append(f"NEW METHOD:")
        report_lines.append(f"  Success: {new.get('success', False)}")
        report_lines.append(f"  Duration: {new.get('duration', 0):.2f}s")
        if new.get('error'):
            report_lines.append(f"  Error: {new['error']}")
        if new.get('quality'):
            q = new['quality']
            report_lines.append(f"  Completeness: {q['completeness_score']}%")
            report_lines.append(f"  Indicators: {q['num_indicators']}")
            report_lines.append(f"  Citations: {q['citation_count']}")
        
        # Comparison
        if result.get('comparison'):
            comp = result['comparison']
            report_lines.append(f"COMPARISON:")
            report_lines.append(f"  Time Difference: {comp['time_difference']:.2f}s ({comp['time_improvement_pct']:.1f}%)")
            report_lines.append(f"  Completeness Diff: {comp['completeness_diff']:+d}%")
            report_lines.append(f"  Indicators Diff: {comp['indicators_diff']:+d}")
            report_lines.append(f"  Citations Diff: {comp['citations_diff']:+d}")
        
        report_lines.append("")
    
    return "\n".join(report_lines)


def main():
    """Main test execution"""
    print("=" * 80)
    print("MEL PLAN GENERATION COMPARISON TEST")
    print("=" * 80)
    print(f"Testing {len(TEST_PROGRAMS)} program cases...")
    print("This may take several minutes...")
    
    all_results = []
    
    for test_program in TEST_PROGRAMS:
        try:
            result = run_comparison_test(test_program)
            all_results.append(result)
        except Exception as e:
            print(f"\nFatal error testing {test_program['name']}: {e}")
            traceback.print_exc()
    
    # Generate report
    report = generate_report(all_results)
    
    # Save report
    report_file = f"mel_comparison_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    with open(report_file, 'w') as f:
        f.write(report)
    
    print("\n" + "=" * 80)
    print("TEST COMPLETE")
    print("=" * 80)
    print(f"\nReport saved to: {report_file}")
    print("\n" + report)
    
    # Save detailed results as JSON
    json_file = f"mel_comparison_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    # Remove plans from JSON (too large)
    json_results = []
    for result in all_results:
        json_result = result.copy()
        if 'plan' in json_result.get('old_method', {}):
            json_result['old_method']['plan_size'] = len(json.dumps(json_result['old_method']['plan']))
            del json_result['old_method']['plan']
        if 'plan' in json_result.get('new_method', {}):
            json_result['new_method']['plan_size'] = len(json.dumps(json_result['new_method']['plan']))
            del json_result['new_method']['plan']
        json_results.append(json_result)
    
    with open(json_file, 'w') as f:
        json.dump(json_results, f, indent=2)
    
    print(f"Detailed results (JSON) saved to: {json_file}")


if __name__ == "__main__":
    main()

