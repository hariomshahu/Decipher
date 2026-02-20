#!/usr/bin/env python3
"""
Quick Test Script: Compare Old vs New MEL Plan Generation

A simplified version that tests one program case quickly.
Useful for rapid iteration and testing.
"""

import os
import json
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# Import functions
try:
    from mel_agent_api import call_nova_pro, build_mel_generation_prompt, retrieval_system, filter_extractor
    from mel_agent_improvements import extract_data_from_sources, generate_mel_plan_multi_step
except ImportError as e:
    print(f"Error importing modules: {e}")
    print("Make sure you're in the new-rag directory")
    exit(1)


# Simple test case
TEST_PROGRAM = {
    "program_name": "Rural Health Improvement Initiative",
    "description": "A health program focused on reducing maternal and child mortality in rural areas.",
    "objectives": ["Reduce maternal mortality by 30%", "Increase vaccination coverage to 90%"],
    "duration": "3 years (2024-2027)",
    "location": "Kenya",
    "target_beneficiaries": "Rural women and children under 5",
    "budget": "$2.5 million USD",
    "sectors": ["Health"],
    "organizations": ["Ministry of Health"]
}


def quick_retrieve_sources(program_info):
    """Quick source retrieval"""
    query = f"{program_info['program_name']} {program_info.get('location', '')} {' '.join(program_info.get('sectors', []))}"
    
    try:
        filters = filter_extractor.extract_filters_from_query(query)
        results = retrieval_system.method5_hybrid_current(query=query, filters=filters, top_k=20)
        
        if not results or 'results' not in results:
            return [], ""
        
        chunks = results['results']
        
        # Simple source grouping
        sources = {}
        for chunk in chunks[:20]:
            metadata = chunk.get('metadata', {})
            title = metadata.get('title', 'Document')
            s3_key = metadata.get('s3_key', title)
            
            if s3_key not in sources:
                sources[s3_key] = {
                    'title': title,
                    'chunks': [chunk.get('text', '')],
                    'score': chunk.get('score', 0)
                }
            else:
                sources[s3_key]['chunks'].append(chunk.get('text', ''))
        
        source_list = list(sources.values())[:5]  # Top 5 sources
        
        # Build simple context
        context_parts = []
        for idx, source in enumerate(source_list, 1):
            source['display_id'] = idx
            context_parts.append(f"[Source {idx}] {source['title']}\n{source['chunks'][0][:500]}")
        
        return source_list, "\n\n---\n\n".join(context_parts)
    except Exception as e:
        print(f"Error retrieving sources: {e}")
        return [], ""


def test_old_method(program_info):
    """Test old single-step method"""
    print("\n[OLD METHOD]")
    print("=" * 60)
    
    start = time.time()
    
    try:
        # Retrieve sources
        print("Retrieving sources...")
        sources, context = quick_retrieve_sources(program_info)
        print(f"Found {len(sources)} sources")
        
        # Generate
        print("Generating MEL plan...")
        prompt = build_mel_generation_prompt(program_info, context, sources)
        
        system_prompt = "You are an expert MEL consultant. Generate a comprehensive MEL plan."
        response = call_nova_pro(prompt, system_prompt=system_prompt, max_tokens=4096, temperature=0.7)
        
        # Parse JSON
        response_clean = response.strip()
        if response_clean.startswith("```json"):
            response_clean = response_clean[7:]
        elif response_clean.startswith("```"):
            response_clean = response_clean[3:]
        if response_clean.endswith("```"):
            response_clean = response_clean[:-3]
        
        import re
        json_match = re.search(r'\{.*\}', response_clean, re.DOTALL)
        if json_match:
            plan = json.loads(json_match.group())
        else:
            plan = json.loads(response_clean)
        
        duration = time.time() - start
        
        # Analyze
        num_indicators = len(plan.get('indicators', []))
        has_exec_summary = bool(plan.get('executive_summary'))
        has_theory_of_change = bool(plan.get('theory_of_change'))
        
        # Count citations
        plan_str = json.dumps(plan)
        citations = len(set(re.findall(r'\[(\d+)\]', plan_str)))
        
        print(f"✓ Success in {duration:.2f}s")
        print(f"  Indicators: {num_indicators}")
        print(f"  Citations: {citations}")
        print(f"  Has exec summary: {has_exec_summary}")
        print(f"  Has theory of change: {has_theory_of_change}")
        
        return {
            'success': True,
            'duration': duration,
            'indicators': num_indicators,
            'citations': citations,
            'has_exec_summary': has_exec_summary,
            'plan': plan
        }
        
    except Exception as e:
        duration = time.time() - start
        print(f"✗ Failed in {duration:.2f}s: {e}")
        return {
            'success': False,
            'duration': duration,
            'error': str(e)
        }


def test_new_method(program_info):
    """Test new multi-step method"""
    print("\n[NEW METHOD]")
    print("=" * 60)
    
    start = time.time()
    
    try:
        # Retrieve sources
        print("Retrieving sources...")
        sources, _ = quick_retrieve_sources(program_info)
        print(f"Found {len(sources)} sources")
        
        # Extract data
        print("Extracting data from sources...")
        extracted_data = extract_data_from_sources(sources, program_info, call_nova_pro)
        print(f"Extracted data keys: {list(extracted_data.keys())}")
        
        # Generate multi-step
        print("Generating MEL plan (multi-step)...")
        status_msgs = []
        
        def yield_status(msg):
            status_msgs.append(msg)
            print(f"  → {msg}")
        
        plan = generate_mel_plan_multi_step(
            program_info, sources, extracted_data,
            call_nova_pro, yield_status
        )
        
        duration = time.time() - start
        
        # Analyze
        num_indicators = len(plan.get('indicators', []))
        has_exec_summary = bool(plan.get('executive_summary'))
        has_theory_of_change = bool(plan.get('theory_of_change'))
        
        # Count citations
        plan_str = json.dumps(plan)
        import re
        citations = len(set(re.findall(r'\[(\d+)\]', plan_str)))
        
        print(f"✓ Success in {duration:.2f}s")
        print(f"  Steps completed: {len(status_msgs)}")
        print(f"  Indicators: {num_indicators}")
        print(f"  Citations: {citations}")
        print(f"  Has exec summary: {has_exec_summary}")
        print(f"  Has theory of change: {has_theory_of_change}")
        
        return {
            'success': True,
            'duration': duration,
            'steps': len(status_msgs),
            'indicators': num_indicators,
            'citations': citations,
            'has_exec_summary': has_exec_summary,
            'plan': plan
        }
        
    except Exception as e:
        duration = time.time() - start
        print(f"✗ Failed in {duration:.2f}s: {e}")
        import traceback
        traceback.print_exc()
        return {
            'success': False,
            'duration': duration,
            'error': str(e)
        }


def main():
    print("=" * 60)
    print("QUICK MEL GENERATION COMPARISON TEST")
    print("=" * 60)
    print(f"\nTest Program: {TEST_PROGRAM['program_name']}")
    print(f"Location: {TEST_PROGRAM['location']}")
    print(f"Sectors: {', '.join(TEST_PROGRAM['sectors'])}")
    
    # Test old method
    old_result = test_old_method(TEST_PROGRAM)
    
    # Test new method
    new_result = test_new_method(TEST_PROGRAM)
    
    # Comparison
    print("\n" + "=" * 60)
    print("COMPARISON")
    print("=" * 60)
    
    if old_result.get('success') and new_result.get('success'):
        print(f"\nTime:")
        print(f"  Old: {old_result['duration']:.2f}s")
        print(f"  New: {new_result['duration']:.2f}s")
        print(f"  Difference: {new_result['duration'] - old_result['duration']:+.2f}s")
        
        print(f"\nIndicators:")
        print(f"  Old: {old_result.get('indicators', 0)}")
        print(f"  New: {new_result.get('indicators', 0)}")
        print(f"  Difference: {new_result.get('indicators', 0) - old_result.get('indicators', 0):+d}")
        
        print(f"\nCitations:")
        print(f"  Old: {old_result.get('citations', 0)}")
        print(f"  New: {new_result.get('citations', 0)}")
        print(f"  Difference: {new_result.get('citations', 0) - old_result.get('citations', 0):+d}")
        
        print(f"\nCompleteness:")
        old_complete = sum([
            old_result.get('has_exec_summary', False),
            old_result.get('has_theory_of_change', False)
        ])
        new_complete = sum([
            new_result.get('has_exec_summary', False),
            new_result.get('has_theory_of_change', False)
        ])
        print(f"  Old: {old_complete}/2 key sections")
        print(f"  New: {new_complete}/2 key sections")
    
    # Save results
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    results = {
        'test_program': TEST_PROGRAM,
        'old_method': {k: v for k, v in old_result.items() if k != 'plan'},
        'new_method': {k: v for k, v in new_result.items() if k != 'plan'}
    }
    
    results_file = f"quick_test_results_{timestamp}.json"
    with open(results_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"\nResults saved to: {results_file}")


if __name__ == "__main__":
    main()



