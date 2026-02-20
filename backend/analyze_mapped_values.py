#!/usr/bin/env python3
"""
Analyze Mapped Values in taxonomy_mappings_perfect.json

Extracts all unique mapped values (targets) from the taxonomy mappings
and generates a comprehensive analysis report.
"""

import json
from collections import Counter, defaultdict
from pathlib import Path

MAPPING_FILE = "checkpoints/taxonomy_mappings_perfect.json"
OUTPUT_FILE = "checkpoints/mapped_values_analysis.json"

def load_mappings():
    """Load taxonomy mappings"""
    with open(MAPPING_FILE, 'r') as f:
        return json.load(f)

def extract_unique_mapped_values(mappings):
    """Extract all unique mapped values for each field"""
    results = {}
    
    for field, field_mappings in mappings.items():
        print(f"\n🔍 Analyzing {field}...")
        
        # Collect all mapped values (targets)
        all_mapped_values = []
        
        for original, mapped in field_mappings.items():
            # Handle arrays (for fiscal_year, country, etc.)
            if isinstance(mapped, list):
                all_mapped_values.extend(mapped)
            else:
                all_mapped_values.append(mapped)
        
        # Count occurrences
        value_counts = Counter(all_mapped_values)
        
        # Separate unknowns
        unknown_count = value_counts.get('unknown', 0)
        known_values = {k: v for k, v in value_counts.items() if k != 'unknown'}
        
        # Statistics
        total_mappings = len(field_mappings)
        unique_targets = len(known_values)
        
        print(f"   Total original values: {total_mappings}")
        print(f"   Unique mapped targets: {unique_targets}")
        print(f"   'unknown' count: {unknown_count}")
        print(f"   Coverage: {((total_mappings - unknown_count) / total_mappings * 100):.1f}%")
        
        results[field] = {
            'total_original_values': total_mappings,
            'unique_mapped_targets': unique_targets,
            'unknown_count': unknown_count,
            'coverage_percent': round((total_mappings - unknown_count) / total_mappings * 100, 2),
            'mapped_values': sorted(known_values.keys()),
            'value_counts': dict(sorted(value_counts.items(), key=lambda x: x[1], reverse=True)),
            'top_10_targets': dict(sorted(value_counts.items(), key=lambda x: x[1], reverse=True)[:10])
        }
    
    return results

def analyze_fiscal_year_ranges(mappings):
    """Special analysis for fiscal year - detect ranges"""
    fiscal_mappings = mappings.get('fiscal_year', {})
    
    ranges = []
    single_years = []
    unknown = []
    
    for original, mapped in fiscal_mappings.items():
        if isinstance(mapped, list):
            ranges.append({
                'original': original,
                'mapped': mapped,
                'years': len(mapped)
            })
        elif mapped == 'unknown':
            unknown.append(original)
        else:
            single_years.append(mapped)
    
    print(f"\n📅 Fiscal Year Range Analysis:")
    print(f"   Single years: {len(single_years)}")
    print(f"   Year ranges: {len(ranges)}")
    print(f"   Unknown: {len(unknown)}")
    
    if ranges:
        print(f"\n   Sample ranges:")
        for r in ranges[:10]:
            print(f"      '{r['original']}' → {r['mapped']}")
    
    return {
        'single_years': len(single_years),
        'ranges': len(ranges),
        'unknown': len(unknown),
        'sample_ranges': ranges[:20]  # Keep top 20 for review
    }

def find_non_standard_values(results, standard_lists):
    """Find mapped values that aren't in predefined standard lists"""
    issues = {}
    
    for field, standard_values in standard_lists.items():
        if field not in results:
            continue
        
        mapped_values = set(results[field]['mapped_values'])
        standard_set = set(standard_values)
        
        non_standard = mapped_values - standard_set
        
        if non_standard:
            issues[field] = {
                'non_standard_values': sorted(list(non_standard)),
                'count': len(non_standard)
            }
            print(f"\n⚠️  {field}: Found {len(non_standard)} non-standard values")
            for val in sorted(list(non_standard))[:20]:
                # Count how many original values map to this
                count = results[field]['value_counts'].get(val, 0)
                print(f"      '{val}' ({count} mappings)")
    
    return issues

def main():
    print("="*80)
    print("ANALYZING MAPPED VALUES IN taxonomy_mappings_perfect.json")
    print("="*80)
    
    # Load mappings
    print(f"\n📂 Loading {MAPPING_FILE}...")
    mappings = load_mappings()
    
    print(f"✓ Loaded mappings for {len(mappings)} fields:")
    for field in mappings.keys():
        print(f"   • {field}")
    
    # Extract unique mapped values
    print("\n" + "="*80)
    results = extract_unique_mapped_values(mappings)
    
    # Special analysis for fiscal year
    if 'fiscal_year' in mappings:
        fiscal_analysis = analyze_fiscal_year_ranges(mappings)
        results['fiscal_year']['range_analysis'] = fiscal_analysis
    
    # Define standard lists (for validation)
    standard_lists = {
        'region': [
            'Sub-Saharan Africa',
            'Asia & Pacific',
            'Latin America & Caribbean',
            'Middle East & North Africa',
            'Europe & Eurasia'
        ],
        'sectors': [
            'Agriculture & Food Security',
            'Democracy & Governance',
            'Economic Growth & Trade',
            'Education',
            'Environment & Climate Change',
            'Gender & Women Empowerment',
            'Health',
            'Humanitarian Assistance',
            'Peace & Security',
            'Water & Sanitation'
        ],
        'target_beneficiaries': [
            'Women',
            'Children',
            'Youth',
            'Farmers',
            'Small Businesses',
            'Rural Communities',
            'Urban Communities',
            'Indigenous Peoples',
            'Refugees',
            'Internally Displaced Persons (IDPs)',
            'People with Disabilities',
            'Elderly',
            'Local Government',
            'Civil Society Organizations',
            'Private Sector',
            'General Population'
        ]
    }
    
    # Find non-standard values
    print("\n" + "="*80)
    print("CHECKING FOR NON-STANDARD VALUES")
    print("="*80)
    issues = find_non_standard_values(results, standard_lists)
    
    # Save results
    output = {
        'summary': results,
        'non_standard_values': issues,
        'standard_lists_used': standard_lists
    }
    
    with open(OUTPUT_FILE, 'w') as f:
        json.dump(output, f, indent=2)
    
    print(f"\n✅ Analysis complete! Results saved to: {OUTPUT_FILE}")
    
    # Print summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    
    for field, data in results.items():
        print(f"\n{field.upper()}:")
        print(f"   Unique targets: {data['unique_mapped_targets']}")
        print(f"   Coverage: {data['coverage_percent']}%")
        print(f"   Unknown: {data['unknown_count']}")
        
        # Show top 5 most common targets
        print(f"   Top 5 targets:")
        for i, (value, count) in enumerate(list(data['top_10_targets'].items())[:5], 1):
            if value != 'unknown':
                print(f"      {i}. {value}: {count} mappings")
    
    print("\n" + "="*80)
    print(f"📊 Full analysis saved to: {OUTPUT_FILE}")
    print("="*80)

if __name__ == "__main__":
    main()



